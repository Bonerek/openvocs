#!/usr/bin/env python3
"""Local outbound-auto peer: rejects, answers/BYE, then times out a call.

Run only with outgoing_auto targeting sip:retry-test@SIP_HOST:5094,
retry_delay_seconds=2 and dial_timeout_seconds=2. No external calls.
"""
import argparse
import json
import re
import select
import socket
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    config = json.load(open(args.config))
    host = config['sip_host']
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((host, 5094))
    media = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    media.bind((host, 53008))
    calls = {}
    invitations = []
    answered_at = None
    bye_at = None
    timeout_at = None
    bye_sent = False
    bye_ok = False
    cancelled = False
    start = time.monotonic()

    def headers(text):
        return dict((a.lower(), b.strip()) for a, b in
                    (line.split(':', 1) for line in text.split('\r\n')[1:] if ':' in line))

    def reply(text, destination, code, body=''):
        h = headers(text)
        to = h['to'] if ';tag=' in h['to'] else h['to'] + ';tag=retry-peer'
        response = ('SIP/2.0 %s\r\nVia: %s\r\nFrom: %s\r\nTo: %s\r\nCall-ID: %s\r\n'
                    'CSeq: %s\r\nContact: <sip:retry-test@%s:5094>\r\n' %
                    (code, h['via'], h['from'], to, h['call-id'], h['cseq'], host))
        if body:
            response += 'Content-Type: application/sdp\r\n'
        sock.sendto((response + 'Content-Length: %d\r\n\r\n%s' % (len(body), body)).encode(), destination)

    try:
        while time.monotonic() - start < 18:
            now = time.monotonic()
            if answered_at and not bye_sent and now - answered_at >= 0.8:
                text, destination = calls[invitations[1][0]]
                h = headers(text)
                contact = re.search(r'<([^>]+)>', h['contact']).group(1)
                bye = ('BYE %s SIP/2.0\r\nVia: SIP/2.0/UDP %s:5094;branch=z9hG4bKretry-bye\r\n'
                       'From: %s;tag=retry-peer\r\nTo: %s\r\nCall-ID: %s\r\nCSeq: 2 BYE\r\n'
                       'Max-Forwards: 70\r\nContent-Length: 0\r\n\r\n' %
                       (contact, host, h['to'], h['from'], h['call-id']))
                sock.sendto(bye.encode(), destination)
                bye_sent = True
                bye_at = now
            if not select.select([sock], [], [], 0.02)[0]:
                continue
            data, source = sock.recvfrom(16384)
            text = data.decode()
            h = headers(text)
            cid = h.get('call-id')
            if text.startswith('INVITE '):
                if cid not in calls:
                    calls[cid] = (text, source)
                    invitations.append((cid, now))
                number = [i[0] for i in invitations].index(cid) + 1
                if number == 1:
                    reply(text, source, '486 Busy Here')
                elif number == 2:
                    assert invitations[1][1] - invitations[0][1] >= 1.8, 'Retry ignored configured delay'
                    body = ('v=0\r\no=- 1 1 IN IP4 %s\r\ns=retry-test\r\nc=IN IP4 %s\r\nt=0 0\r\n'
                            'm=audio 53008 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\na=sendrecv\r\n' % (host, host))
                    reply(text, source, '200 OK', body)
                elif number == 3:
                    assert bye_at and now - bye_at >= 1.8, 'No delayed retry after BYE'
                    reply(text, source, '180 Ringing')
                    if timeout_at is None:
                        timeout_at = now
                elif number == 4:
                    assert timeout_at and now - timeout_at >= 3.8, 'No timeout plus delayed retry'
                    reply(text, source, '486 Busy Here')
                    assert bye_ok and cancelled
                    print(json.dumps({'retry_after_busy': True, 'retry_after_bye': True,
                                      'retry_after_timeout': True, 'attempts': 4,
                                      'busy_retry_seconds': round(invitations[1][1] - invitations[0][1], 2)}))
                    return
            elif text.startswith('ACK ') and len(invitations) >= 2 and cid == invitations[1][0]:
                answered_at = answered_at or now
            elif text.startswith('CANCEL '):
                reply(text, source, '200 OK')
                reply(calls[cid][0], source, '487 Request Terminated')
                cancelled = True
            elif text.startswith('SIP/2.0 200') and 'BYE' in h.get('cseq', ''):
                bye_ok = True
        raise AssertionError('Automatic retry test timed out')
    finally:
        sock.close()
        media.close()


if __name__ == '__main__':
    main()
