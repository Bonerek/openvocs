#!/usr/bin/env python3
"""Verify real SDP and RTP packet sizes/timestamps on loopback, without voice services."""
import argparse
import re
import select
import signal
import socket
import struct
import subprocess
import time
import uuid

def check(probe, ptime, codec):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sip, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as rtp:
        sip.bind(('127.0.0.1', 0)); rtp.bind(('127.0.0.1', 0))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as allocation:
            allocation.bind(('127.0.0.1', 0)); port = allocation.getsockname()[1]
        process = subprocess.Popen([probe, str(ptime), str(port)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
        try:
            ready = False; deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if not select.select([process.stdout], [], [], .2)[0]: continue
                line = process.stdout.readline()
                if not line: break
                if b'READY' in line: ready = True; break
            assert ready, 'Packetization probe did not initialize'
            peer = sip.getsockname()[1]; pt = 0 if codec == 'PCMU' else 8
            identity = str(uuid.uuid4()); branch = 'z9hG4bK' + uuid.uuid4().hex
            uri = 'sip:probe@127.0.0.1:%d' % port
            origin = '<sip:peer@127.0.0.1:%d>;tag=peer' % peer
            body = ('v=0\r\no=peer 1 1 IN IP4 127.0.0.1\r\ns=packetization\r\n'
                    'c=IN IP4 127.0.0.1\r\nt=0 0\r\nm=audio %d RTP/AVP %d\r\n'
                    'a=rtpmap:%d %s/8000\r\na=ptime:20\r\na=sendrecv\r\n') % (rtp.getsockname()[1], pt, pt, codec)
            invite = ('INVITE %s SIP/2.0\r\nVia: SIP/2.0/UDP 127.0.0.1:%d;branch=%s;rport\r\n'
                      'From: %s\r\nTo: <%s>\r\nCall-ID: %s\r\nCSeq: 1 INVITE\r\n'
                      'Max-Forwards: 70\r\nContact: <sip:peer@127.0.0.1:%d>\r\n'
                      'Content-Type: application/sdp\r\nContent-Length: %d\r\n\r\n%s') % (uri, peer, branch, origin, uri, identity, peer, len(body), body)
            sip.sendto(invite.encode(), ('127.0.0.1', port))
            sip.settimeout(5)
            while True:
                response = sip.recv(16384).decode()
                if response.startswith('SIP/2.0 200 '): break
                assert not re.match(r'SIP/2.0 [456]', response), response
            assert 'a=ptime:%d\r\n' % ptime in response, response
            target = re.search(r'^To:\s*(.*)\r$', response, re.M | re.I).group(1)
            def request(method, sequence):
                return ('%s %s SIP/2.0\r\nVia: SIP/2.0/UDP 127.0.0.1:%d;branch=z9hG4bK%s;rport\r\n'
                        'From: %s\r\nTo: %s\r\nCall-ID: %s\r\nCSeq: %d %s\r\n'
                        'Max-Forwards: 70\r\nContent-Length: 0\r\n\r\n') % (method, uri, peer, uuid.uuid4().hex, origin, target, identity, sequence, method)
            sip.sendto(request('ACK', 1).encode(), ('127.0.0.1', port))
            packets = []; deadline = time.monotonic() + 5
            while len(packets) < 12 and time.monotonic() < deadline:
                if not select.select([rtp], [], [], .2)[0]: continue
                data = rtp.recv(4096)
                if len(data) < 12 or data[1] & 127 != pt: continue
                offset = 12 + 4 * (data[0] & 15)
                if data[0] & 16: offset += 4 + 4 * struct.unpack_from('!H', data, offset + 2)[0]
                size = len(data) - offset - (data[-1] if data[0] & 32 else 0)
                sequence, timestamp = struct.unpack_from('!HI', data, 2)
                packets.append((sequence, timestamp, size))
            assert len(packets) == 12, 'No steady RTP output'
            assert all(p[2] == ptime * 8 for p in packets), packets
            adjacent = [(a, b) for a, b in zip(packets, packets[1:]) if (b[0] - a[0]) & 65535 == 1]
            assert len(adjacent) >= 8, packets
            assert all((b[1] - a[1]) & 0xffffffff == ptime * 8 for a, b in adjacent), packets
            sip.sendto(request('BYE', 2).encode(), ('127.0.0.1', port))
            sip.recv(16384)
            print('PACKETIZATION_OK codec=%s ptime=%d payload=%d packets=%d' % (codec, ptime, ptime * 8, len(packets)))
        finally:
            process.send_signal(signal.SIGINT)
            try: process.communicate(timeout=8)
            except subprocess.TimeoutExpired: process.kill(); process.communicate()

if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--probe', default='./packetization_probe')
    args = parser.parse_args()
    for codec in ('PCMU', 'PCMA'):
        for ptime in (10, 20, 30, 60, 120): check(args.probe, ptime, codec)
