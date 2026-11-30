#!/usr/bin/env python3
"""Local SIP peer + real OPENVOCS integration test (no external phone calls).

Run on the OPENVOCS host while the gateway uses config.integration.json.
Uses a dedicated test call in the SIP loop and sends test tones into that loop.
Python 3.6-3.12 (audioop), Node >=22 and libopus are required.
"""
import argparse
import audioop
import ctypes
import ctypes.util
import json
import math
import re
import select
import socket
import struct
import subprocess
import sys
import time
import uuid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    parser.add_argument('--url', required=True)
    parser.add_argument('--user', default='test')
    parser.add_argument('--role', required=True)
    parser.add_argument('--multicast', required=True)
    parser.add_argument('--multicast-port', type=int, required=True)
    parser.add_argument('--remote-hangup', action='store_true')
    parser.add_argument('--incoming', action='store_true')
    parser.add_argument('--codec', choices=['PCMU', 'PCMA'], default='PCMU')
    parser.add_argument('--line', help='Select a line id from the multi-line configuration')
    parser.add_argument('--manual', action='store_true', help='Answer an incoming call through the operator API')
    parser.add_argument('--reject', action='store_true')
    parser.add_argument('--caller-cancel', action='store_true')
    parser.add_argument('--protocol', choices=['rc', 'legacy'], default='rc')
    args = parser.parse_args()
    config = json.load(open(args.config))
    wrong_loop = next((l['loop_id'] for l in config.get('lines', []) if l['mode'] == 'outgoing_manual'), None)
    if args.line:
        line = next(l for l in config['lines'] if l['id'] == args.line)
        config = dict(config, loop_id=line['loop_id'], inbound_loop_id=line['loop_id'],
                      inbound_user=line.get('extension', ''), target_uri=line.get('target_uri', ''),
                      dial_number=line.get('dial_number', line.get('target_uri', 'configured')))
    payload_type = 8 if args.codec == 'PCMA' else 0
    encode_g711 = audioop.lin2alaw if args.codec == 'PCMA' else audioop.lin2ulaw
    decode_g711 = audioop.alaw2lin if args.codec == 'PCMA' else audioop.ulaw2lin
    host = config['sip_host']
    peer_port = 5092 if args.incoming else 5090
    rtp_port = 53004 if args.incoming else 53000
    sip = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sip.bind((host, peer_port))
    rtp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rtp.bind((host, rtp_port))
    multicast = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    multicast.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    multicast.bind(('', args.multicast_port))
    multicast.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                        socket.inet_aton(args.multicast) + socket.inet_aton(config['multicast_interface']))
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sender.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF,
                     socket.inet_aton(config['multicast_interface']))
    opus = ctypes.CDLL(ctypes.util.find_library('opus'))
    opus.opus_encoder_create.restype = ctypes.c_void_p
    opus.opus_encoder_create.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       ctypes.POINTER(ctypes.c_int)]
    opus.opus_encode.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16),
                                ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
    opus.opus_encoder_destroy.argtypes = [ctypes.c_void_p]
    error = ctypes.c_int()
    encoder = opus.opus_encoder_create(48000, 1, 2048, ctypes.byref(error))
    assert encoder and error.value == 0
    pcm48 = (ctypes.c_int16 * 960)(*[int(9000 * math.sin(2 * math.pi * 600 * n / 48000)) for n in range(960)])
    pcm8 = struct.pack('<160h', *[int(9000 * math.sin(2 * math.pi * 1000 * n / 8000)) for n in range(160)])
    g711 = encode_g711(pcm8, 2)
    password = __import__('os').environ.get('OV_TEST_PASSWORD')
    if not password:
        raise RuntimeError('Set OV_TEST_PASSWORD for the existing test account')
    js = r'''
const o=JSON.parse(process.argv[1]); const ws=new WebSocket(o.url),client=crypto.randomUUID(),pending=new Map();
function req(event,parameter={}){if(o.protocol==='rc')event=({call:'sip_call',hangup:'sip_hangup',list_calls:'sip_get_calls'})[event]||event;const uuid=crypto.randomUUID();return new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error(event+' timeout')),6000);pending.set(uuid,{resolve,reject,timer});ws.send(JSON.stringify({event,uuid,client,parameter}))})}
ws.onmessage=e=>{const r=JSON.parse(e.data),p=pending.get(r.uuid);if(p){clearTimeout(p.timer);pending.delete(r.uuid);r.error?p.reject(Error(JSON.stringify(r.error))):p.resolve(r.response)}};
ws.onopen=async()=>{try{
await req('login',{user:o.user,password:process.env.OV_TEST_PASSWORD});await req('authorize',{role:o.role});
let call;
if(o.incoming){for(let i=0;i<35;i++){const c=await req('list_calls');const id=Object.keys(c.calls).find(id=>c.calls[id].loop===o.loop);if(id){call={'call-id':id};break}await new Promise(r=>setTimeout(r,200))}if(!call)throw Error('Incoming call not registered')}
else{call=await req('call',{loop:o.loop,destination:o.number});let rejected=false;try{await req('call',{loop:o.loop,destination:o.number})}catch(e){rejected=true}if(!rejected)throw Error('Second call was not rejected')}
if(o.manual&&o.wrongLoop){let denied=false;try{await req('sip_action',{loop:o.wrongLoop,call:call['call-id'],action:'answer'})}catch{denied=true}if(!denied)throw Error('Cross-loop action was allowed')}
if(o.reject||o.callerCancel){if(o.reject)await req('sip_action',{loop:o.loop,call:call['call-id'],action:'reject'});await new Promise(r=>setTimeout(r,1800));const after=await req('list_calls');if(after.calls[call['call-id']])throw Error('Pending call leaked');console.log('PENDING_CALL_CLEANUP_OK');ws.close();return}
if(o.manual){await new Promise(r=>setTimeout(r,1000));const accepted=await Promise.allSettled([req('sip_action',{loop:o.loop,call:call['call-id'],action:'answer'}),req('sip_action',{loop:o.loop,call:call['call-id'],action:'answer'})]);if(accepted.filter(r=>r.status==='fulfilled').length!==1)throw Error('Answer race did not have exactly one winner')}
await new Promise(r=>setTimeout(r,6500));const calls=await req('list_calls');
if(!o.remoteHangup){if(!calls.calls[call['call-id']])throw Error('Call was not retained');await req(o.line?'sip_action':'hangup',{loop:o.loop,call:call['call-id'],action:'hangup'});await new Promise(r=>setTimeout(r,700))}
const after=await req('list_calls');if(after.calls[call['call-id']])throw Error('Call leaked');console.log('CALL_LIFECYCLE_AND_BUSY_OK');ws.close()}catch(e){console.error(e.message);process.exit(1)}};
'''
    options = dict(url=args.url, user=args.user, role=args.role,
                   loop=config['inbound_loop_id'] if args.incoming else config['loop_id'],
                   number=config['dial_number'], remoteHangup=args.remote_hangup, incoming=args.incoming,
                   manual=args.manual, line=args.line, reject=args.reject,
                   callerCancel=args.caller_cancel, wrongLoop=wrong_loop, protocol=args.protocol)
    env = dict(__import__('os').environ, NODE_TLS_REJECT_UNAUTHORIZED='0')
    control = subprocess.Popen(['node', '--no-warnings', '-e', js, json.dumps(options)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    remote = None
    connected_at = None
    ringing_at = None
    sequence = 1
    next_frame = time.monotonic()
    start = time.monotonic()
    outbound_rms = []
    quiet_rms = []
    injected_frames = 0
    gateway_opus_frames = 0
    bye = False
    invite = None
    sip_destination = None
    remote_bye_sent = False
    ssrc = 0x11223344
    incoming_id = str(uuid.uuid4())
    busy_id = str(uuid.uuid4())
    wrong_id = str(uuid.uuid4())
    busy_rejected = False
    wrong_rejected = False
    pending_ended = False
    cancel_sent = False
    remote_to = None
    gateway_contact = None
    gateway = (host, config.get('sip_port', 5060))

    def incoming_request(method, call_id, target=None, to=None, body=''):
        target = target or ('sip:%s@%s:%d' % (config.get('inbound_user', 'SIPin'), *gateway))
        text = ('%s %s SIP/2.0\r\nVia: SIP/2.0/UDP %s:%d;branch=z9hG4bK%s-%s\r\n'
                'From: <sip:fixture@%s:%d>;tag=fixture-%s\r\nTo: %s\r\n'
                'Call-ID: %s\r\nCSeq: %d %s\r\nContact: <sip:fixture@%s:%d>\r\n'
                'Max-Forwards: 70\r\n' %
                (method, target, host, peer_port, call_id, method, host, peer_port, call_id,
                 to or ('<%s>' % target), call_id, 2 if method == 'BYE' else 1, method, host, peer_port))
        if body:
            text += 'Content-Type: application/sdp\r\n'
        return (text + 'Content-Length: %d\r\n\r\n%s' % (len(body), body)).encode()

    sdp_offer = ('v=0\r\no=- 1 1 IN IP4 %s\r\ns=local-test\r\nc=IN IP4 %s\r\n'
                 't=0 0\r\nm=audio %d RTP/AVP %d\r\na=rtpmap:%d %s/8000\r\na=sendrecv\r\n' %
                 (host, host, rtp_port, payload_type, payload_type, args.codec))
    if args.incoming:
        sip.sendto(incoming_request('INVITE', wrong_id, target='sip:unknown@%s:%d' % gateway,
                                    body=sdp_offer), gateway)
        sip.sendto(incoming_request('INVITE', incoming_id, body=sdp_offer), gateway)

    def reply(request, destination, code, body=''):
        headers = {}
        for line in request.split('\r\n')[1:]:
            if ':' in line:
                name, value = line.split(':', 1)
                headers[name.lower()] = value.strip()
        to = headers['to']
        if ';tag=' not in to:
            to += ';tag=local-integration-peer'
        response = ('SIP/2.0 %s\r\nVia: %s\r\nFrom: %s\r\nTo: %s\r\n'
                    'Call-ID: %s\r\nCSeq: %s\r\nContact: <sip:loop-test@%s:%d>\r\n' %
                    (code, headers['via'], headers['from'], to, headers['call-id'],
                     headers['cseq'], host, peer_port))
        if body:
            response += 'Content-Type: application/sdp\r\n'
        response += 'Content-Length: %d\r\n\r\n%s' % (len(body), body)
        sip.sendto(response.encode(), destination)

    try:
        while time.monotonic() - start < 15:
            readable, _, _ = select.select([sip, rtp, multicast], [], [], 0.005)
            for sock in readable:
                data, source = sock.recvfrom(8192)
                if sock is sip:
                    text = data.decode()
                    if args.incoming and text.startswith('SIP/2.0 '):
                        headers = {}
                        for line in text.split('\r\n')[1:]:
                            if ':' in line:
                                name, value = line.split(':', 1)
                                headers[name.lower()] = value.strip()
                        call_id = headers.get('call-id')
                        code = int(text.split()[1])
                        if call_id == incoming_id and code == 180 and ringing_at is None:
                            ringing_at = time.monotonic()
                        if call_id == incoming_id and 'INVITE' in headers['cseq'] and code == 200:
                            assert re.search(r'm=audio \d+ RTP/AVP %d(?:\s|\r)' % payload_type, text), text
                            remote_to = headers['to']
                            gateway_contact = re.search(r'<([^>]+)>', headers['contact']).group(1)
                            remote = (re.search(r'c=IN IP4 ([^\r\n]+)', text).group(1),
                                      int(re.search(r'm=audio (\d+)', text).group(1)))
                            sip.sendto(incoming_request('ACK', incoming_id, gateway_contact, remote_to), gateway)
                            if connected_at is None:
                                connected_at = time.monotonic()
                                sip.sendto(incoming_request('INVITE', busy_id, body=sdp_offer), gateway)
                        elif code >= 300 and 'INVITE' in headers.get('cseq', ''):
                            sip.sendto(incoming_request('ACK', call_id, to=headers['to']), gateway)
                            if call_id == busy_id:
                                assert code == 486, text
                                busy_rejected = True
                            elif call_id == wrong_id:
                                assert code == 404, text
                                wrong_rejected = True
                            elif call_id == incoming_id and (args.reject or args.caller_cancel):
                                assert code == (603 if args.reject else 487), text
                                pending_ended = True
                            else:
                                raise AssertionError(text)
                        elif call_id == incoming_id and 'BYE' in headers.get('cseq', '') and code == 200:
                            bye = True
                    elif text.startswith('INVITE '):
                        invite = text
                        sip_destination = source
                        assert args.codec + '/8000' in text
                        remote = (re.search(r'c=IN IP4 ([^\r\n]+)', text).group(1),
                                  int(re.search(r'm=audio (\d+)', text).group(1)))
                        reply(text, source, '200 OK', sdp_offer)
                    elif text.startswith('ACK ') and connected_at is None:
                        connected_at = time.monotonic()
                    elif text.startswith('BYE '):
                        reply(text, source, '200 OK'); bye = True
                    elif text.startswith('OPTIONS '):
                        reply(text, source, '200 OK')
                    elif text.startswith('SIP/2.0 200') and re.search(r'CSeq:.*BYE', text, re.I):
                        bye = True
                elif sock is rtp and len(data) > 12 and data[0] >> 6 == 2 and data[1] & 127 == payload_type:
                    offset = 12 + (data[0] & 15) * 4
                    if data[0] & 16:
                        offset += 4 + struct.unpack('!H', data[offset + 2:offset + 4])[0] * 4
                    value = audioop.rms(decode_g711(data[offset:], 2), 2)
                    if connected_at and time.monotonic() - connected_at < 1.5:
                        quiet_rms.append(value)
                    elif connected_at and time.monotonic() - connected_at > 3:
                        outbound_rms.append(value)
                elif sock is multicast and len(data) > 12 and data[0] >> 6 == 2:
                    if struct.unpack('!I', data[8:12])[0] != ssrc:
                        gateway_opus_frames += 1
            now = time.monotonic()
            if args.caller_cancel and ringing_at and not cancel_sent and now - ringing_at > 0.7:
                cancel = incoming_request('CANCEL', incoming_id).replace(
                    ('z9hG4bK%s-CANCEL' % incoming_id).encode(),
                    ('z9hG4bK%s-INVITE' % incoming_id).encode())
                sip.sendto(cancel, gateway)
                cancel_sent = True
            if args.remote_hangup and connected_at and not remote_bye_sent and now - connected_at > 4.5:
                if args.incoming:
                    sip.sendto(incoming_request('BYE', incoming_id, gateway_contact, remote_to), gateway)
                else:
                    headers = {}
                    for line in invite.split('\r\n')[1:]:
                        if ':' in line:
                            name, value = line.split(':', 1)
                            headers[name.lower()] = value.strip()
                    contact = re.search(r'<([^>]+)>', headers['contact']).group(1)
                    request = ('BYE %s SIP/2.0\r\nVia: SIP/2.0/UDP %s:%d;branch=z9hG4bKlocal-bye\r\n'
                           'From: %s;tag=local-integration-peer\r\nTo: %s\r\nCall-ID: %s\r\n'
                           'CSeq: 2 BYE\r\nMax-Forwards: 70\r\nContent-Length: 0\r\n\r\n' %
                               (contact, host, peer_port, headers['to'], headers['from'], headers['call-id']))
                    sip.sendto(request.encode(), sip_destination)
                remote_bye_sent = True
            if connected_at and not bye and now >= next_frame:
                next_frame = now + 0.020
                packet = struct.pack('!BBHII', 0x80, payload_type, sequence & 65535,
                                     sequence * 160, 0x55667788) + g711
                rtp.sendto(packet, remote)
                if now - connected_at > 2:
                    encoded = ctypes.create_string_buffer(1400)
                    count = opus.opus_encode(encoder, pcm48, 960, encoded, 1400)
                    assert count > 0
                    sender.sendto(struct.pack('!BBHII', 0x80, 100, sequence & 65535,
                                              sequence * 960, ssrc) + encoded.raw[:count],
                                  (args.multicast, args.multicast_port))
                    injected_frames += 1
                sequence += 1
            if control.poll() is not None:
                break
        stdout, stderr = control.communicate(timeout=3)
        assert control.returncode == 0, stderr.decode()
        if args.reject or args.caller_cancel:
            assert pending_ended and connected_at is None, 'Pending call was accepted or not terminated'
            print(json.dumps(dict(pending_cleanup=True, reject=args.reject, caller_cancel=args.caller_cancel)))
            return
        assert bye, 'No SIP BYE received'
        if args.incoming:
            assert busy_rejected and wrong_rejected, 'Missing busy/unknown URI rejection'
        if args.manual:
            assert ringing_at and connected_at - ringing_at > 0.7, 'Manual call was auto-answered'
        assert gateway_opus_frames > 50, 'No SIP -> Opus multicast audio'
        assert injected_frames > 50 and outbound_rms and max(outbound_rms) > 1000, 'No Opus -> G.711 audio'
        assert quiet_rms and max(quiet_rms) < 1000, 'Own SIP audio echoed back from mixer'
        print(json.dumps(dict(call_lifecycle=stdout.decode().strip(), bye=bye,
                              remote_hangup=args.remote_hangup,
                              incoming=args.incoming, busy_rejected=busy_rejected,
                              codec=args.codec,
                              manual_answer=args.manual,
                              gateway_opus_frames=gateway_opus_frames,
                              injected_frames=injected_frames,
                              max_g711_rms=max(outbound_rms),
                              self_echo_rms=max(quiet_rms))))
    finally:
        if control.poll() is None:
            control.kill(); control.wait()
        opus.opus_encoder_destroy(encoder)
        for sock in [sip, rtp, multicast, sender]:
            sock.close()


if __name__ == '__main__':
    main()
