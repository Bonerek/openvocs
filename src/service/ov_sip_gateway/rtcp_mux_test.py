#!/usr/bin/env python3
"""Exercise no/auto/required mux, real RTP+RTCP, rejection, and rapid port reuse."""
import argparse
import json
import os
import re
import signal
import socket
import subprocess
import tempfile
import time
from fixed_ports_test import main, Backend, udp

def outgoing(gateway,policy):
    backend=Backend();sip=udp();sip.settimeout(4);rtp=udp();rtcp=udp();listen=udp();media=udp()
    listen_port=listen.getsockname()[1];listen.close();media_port=media.getsockname()[1];media.close()
    base=24000
    process=None
    try:
        with tempfile.TemporaryDirectory(prefix='openvocs-mux-outgoing-') as folder:
            config={'backend_host':'127.0.0.1','backend_port':backend.port,'sip_host':'127.0.0.1','sip_port':listen_port,'media_host':'127.0.0.1','multicast_interface':'127.0.0.1',
                'lines':[{'id':'outgoing','loop_id':'loop0','mode':'outgoing_manual','target_uri':'sip:peer@127.0.0.1:%d'%sip.getsockname()[1],'rtp_port':base,'media_port':media_port,'rtcp_mux':policy}]}
            path=os.path.join(folder,'config.json')
            with open(path,'w') as stream:json.dump(config,stream)
            with open(os.path.join(folder,'gateway.log'),'w+') as log:
                process=subprocess.Popen([os.path.abspath(gateway),'-c',path],stdout=log,stderr=log)
                try:
                    deadline=time.monotonic()+8
                    while not hasattr(backend,'connection') and time.monotonic()<deadline:time.sleep(.02)
                    while not backend.status()['registered'] and time.monotonic()<deadline:time.sleep(.02)
                    for peer_mux in (False,True):
                        backend.request('call',{'loop':'loop0','callee':'configured'})
                        while True:
                            invite,source=sip.recvfrom(16384);invite=invite.decode()
                            if invite.startswith('INVITE '):break
                        assert ('a=rtcp-mux\r\n' in invite)==(policy!='no'),invite
                        headers=[line for line in invite.split('\r\n') if line.lower().startswith(('via:','from:','to:','call-id:','cseq:'))]
                        headers=[line+';tag=peer' if line.lower().startswith('to:') else line for line in headers]
                        body=('v=0\r\no=peer 1 1 IN IP4 127.0.0.1\r\ns=mux-outgoing\r\nc=IN IP4 127.0.0.1\r\nt=0 0\r\nm=audio %d RTP/AVP 0\r\na=rtpmap:0 PCMU/8000\r\na=rtcp:%d IN IP4 127.0.0.1\r\na=sendrecv\r\n')%(rtp.getsockname()[1],rtcp.getsockname()[1])
                        accepted_mux=peer_mux and policy!='no'
                        if accepted_mux:body+='a=rtcp-mux\r\n'
                        response='SIP/2.0 200 OK\r\n'+'\r\n'.join(headers)+'\r\nContact: <sip:peer@127.0.0.1:%d>\r\nContent-Type: application/sdp\r\nContent-Length: %d\r\n\r\n%s'%(sip.getsockname()[1],len(body),body)
                        sip.sendto(response.encode(),source)
                        rejected=policy=='yes' and not peer_mux
                        if not rejected:
                            deadline=time.monotonic()+3
                            while time.monotonic()<deadline:
                                line=backend.status()['lines']['loop0']
                                if line['state']=='connected':break
                                time.sleep(.02)
                            assert line['state']=='connected',line
                            assert line['media']['live']['rtcp_mux']==accepted_mux,line
                            backend.request('control_call',{'loop':'loop0','call':line['call'],'action':'hangup'})
                        while True:
                            request,source=sip.recvfrom(16384);request=request.decode()
                            if request.startswith('BYE '):break
                        headers=[line for line in request.split('\r\n') if line.lower().startswith(('via:','from:','to:','call-id:','cseq:'))]
                        sip.sendto(('SIP/2.0 200 OK\r\n'+'\r\n'.join(headers)+'\r\nContent-Length: 0\r\n\r\n').encode(),source)
                        deadline=time.monotonic()+3
                        while time.monotonic()<deadline:
                            line=backend.status()['lines']['loop0']
                            if line['state']=='disconnected' and not line['media_closing']:break
                            time.sleep(.02)
                        assert line['state']=='disconnected' and not line['media_closing'],line
                        if rejected:assert 'required RTCP multiplexing' in line['last_error'],line
                        print('OUTGOING_MUX_OK policy=%s peer_mux=%s rejected=%s'%(policy,peer_mux,rejected),flush=True)
                except Exception:
                    log.flush();log.seek(0);print(log.read()[-6000:]);raise
    finally:
        backend.stop=True
        if process:
            process.send_signal(signal.SIGINT)
            try:process.wait(timeout=8)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        backend.close();sip.close();rtp.close();rtcp.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--gateway',required=True)
    gateway=parser.parse_args().gateway
    main(gateway, ['no','auto','yes','auto'], [True,False,True,True])
    for policy in ('no','auto','yes'):outgoing(gateway,policy)
    print('RTCP_MUX_OK no ignores offer; auto falls back/negotiates; yes rejects non-mux; RTP/RTCP verified')
