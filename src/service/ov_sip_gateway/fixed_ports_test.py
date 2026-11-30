#!/usr/bin/env python3
"""Full gateway on loopback with a fake backend: four calls, fixed ports, rapid reuse.
No production manager, multicast network interface or external PBX is contacted.
"""
import argparse
import json
import os
import queue
import re
import select
import signal
import socket
import struct
import subprocess
import tempfile
import threading
import time
import uuid

def udp():
    sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);sock.bind(('127.0.0.1',0));return sock

class Backend:
    def __init__(self):
        self.listener=socket.socket();self.listener.bind(('127.0.0.1',0));self.listener.listen(1)
        self.port=self.listener.getsockname()[1];self.lock=threading.Lock();self.pending={};self.seen=set();self.stop=False
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def send(self,value):
        with self.lock:self.connection.sendall(json.dumps(value).encode())
    def request(self,event,parameter=None):
        identity=uuid.uuid4().hex;target=queue.Queue();self.pending[identity]=target
        self.send({'event':event,'uuid':identity,'parameter':parameter or {}})
        response=target.get(timeout=5);self.pending.pop(identity,None)
        assert 'error' not in response,response
        return response['response']
    def run(self):
        try:
            self.connection,_=self.listener.accept();self.connection.settimeout(.2);buffer='';decoder=json.JSONDecoder()
            while not self.stop:
                try:data=self.connection.recv(65536)
                except socket.timeout:continue
                if not data:break
                buffer+=data.decode()
                while buffer.strip():
                    buffer=buffer.lstrip()
                    try:message,end=decoder.raw_decode(buffer)
                    except ValueError:break
                    buffer=buffer[end:];identity=message['uuid']
                    if 'response' in message:
                        if identity in self.pending:self.pending[identity].put(message)
                        continue
                    event=message['event'];parameter=message.get('parameter',{})
                    if event=='notify':
                        if parameter.get('type')=='new_call' and parameter['id'] not in self.seen:
                            self.seen.add(parameter['id']);self.send({'event':'control_call','uuid':uuid.uuid4().hex,'parameter':{'loop':parameter['loop'],'call':parameter['id'],'action':'answer'}})
                        continue
                    response={}
                    if event=='get_multicast_ip':response={'host':'239.255.252.'+str(int(parameter['loop'][-1])+1),'port':39000}
                    self.send({'event':event,'uuid':identity,'response':response})
        except (OSError,ValueError):
            if not self.stop:self.error='Backend connection closed unexpectedly'
    def status(self):return self.request('get_status')['status']
    def close(self):
        self.stop=True
        if hasattr(self,'connection'):self.connection.close()
        self.listener.close();self.thread.join(timeout=2)

class Peer:
    def __init__(self,index,port,base,mux=False):
        self.index=index;self.port=port;self.base=base;self.sip=udp();self.rtp=udp();self.sip.settimeout(4)
        self.mux=mux;self.rtcp=udp();self.negotiated_mux=False
        self.codec='PCMU' if index%2==0 else 'PCMA';self.pt=0 if index%2==0 else 8
    def invite(self,expected=200):
        while select.select([self.rtp],[],[],0)[0]:self.rtp.recv(4096)
        deadline=time.monotonic()+2
        while True:
            self.identity=uuid.uuid4().hex;self.origin='<sip:peer@127.0.0.1:%d>;tag=peer'%self.sip.getsockname()[1]
            self.uri='sip:line%d@127.0.0.1:%d'%(self.index,self.port);self.target='<'+self.uri+'>';self.branch='z9hG4bK'+uuid.uuid4().hex
            body=('v=0\r\no=peer 1 1 IN IP4 127.0.0.1\r\ns=fixed-ports\r\nc=IN IP4 127.0.0.1\r\nt=0 0\r\nm=audio %d RTP/AVP %d\r\na=rtpmap:%d %s/8000\r\na=sendrecv\r\n')%(self.rtp.getsockname()[1],self.pt,self.pt,self.codec)
            body+='a=rtcp:%d IN IP4 127.0.0.1\r\n'%self.rtcp.getsockname()[1]
            if self.mux:body+='a=rtcp-mux\r\n'
            self.sip.sendto(self.message('INVITE',1,body,self.branch),('127.0.0.1',self.port))
            while True:
                response=self.sip.recv(16384).decode()
                if not response.startswith('SIP/2.0 '):continue
                code=int(response.split()[1])
                if code<200:continue
                self.target=re.search(r'^To:\s*(.*)\r$',response,re.M|re.I).group(1)
                self.sip.sendto(self.message('ACK',1,branch=self.branch if code!=200 else None),('127.0.0.1',self.port))
                break
            if code==486 and expected==200 and time.monotonic()<deadline:time.sleep(.02);continue
            assert code==expected,response
            if expected!=200:return
            self.negotiated_mux='a=rtcp-mux\r\n' in response
            assert re.search(r'm=audio %d RTP/AVP'%self.base,response),response
            return
    def message(self,method,sequence,body='',branch=None):
        text=('%s %s SIP/2.0\r\nVia: SIP/2.0/UDP 127.0.0.1:%d;branch=%s;rport\r\nFrom: %s\r\nTo: %s\r\nCall-ID: %s\r\nCSeq: %d %s\r\nMax-Forwards: 70\r\nContact: <sip:peer@127.0.0.1:%d>\r\n')%(method,self.uri,self.sip.getsockname()[1],branch or 'z9hG4bK'+uuid.uuid4().hex,self.origin,self.target,self.identity,sequence,method,self.sip.getsockname()[1])
        if body:text+='Content-Type: application/sdp\r\n'
        return (text+'Content-Length: %d\r\n\r\n%s'%(len(body),body)).encode()
    def remote_hangup(self):
        self.sip.sendto(self.message('BYE',2),('127.0.0.1',self.port))
        while True:
            response=self.sip.recv(16384).decode()
            if 'CSeq: 2 BYE' in response:assert response.startswith('SIP/2.0 200');return
    def receive_hangup(self):
        while True:
            request=self.sip.recv(16384).decode()
            if not request.startswith('BYE '):continue
            headers=[line for line in request.split('\r\n') if line.lower().startswith(('via:','from:','to:','call-id:','cseq:'))]
            self.sip.sendto(('SIP/2.0 200 OK\r\n'+'\r\n'.join(headers)+'\r\nContent-Length: 0\r\n\r\n').encode(),('127.0.0.1',self.port));return
    def audio(self):
        ssrc=0x44440000+self.index
        report=struct.pack('!BBHI',0x80,201,1,ssrc)+struct.pack('!BBHI',0x81,202,3,ssrc)+b'\x01\x04peer\0\0'
        (self.rtp if self.negotiated_mux else self.rtcp).sendto(report,('127.0.0.1',self.base if self.negotiated_mux else self.base+1))
        for i in range(12):
            self.rtp.sendto(struct.pack('!BBHII',0x80,self.pt,i,i*160,0x44440000+self.index)+bytes([255 if self.pt==0 else 213])*160,('127.0.0.1',self.base))
            time.sleep(.02)
        received=0
        while received<5:
            self.rtp.settimeout(3);data,source=self.rtp.recvfrom(4096)
            if 192<=data[1]<=223:continue
            assert source[1]==self.base and data[1]&127==self.pt,(source,data[:12])
            received+=1
    def verify_rtcp(self):
        sock=self.rtp if self.negotiated_mux else self.rtcp;deadline=time.monotonic()+2
        while time.monotonic()<deadline:
            sock.settimeout(max(.01,deadline-time.monotonic()));data,source=sock.recvfrom(4096)
            if 192<=data[1]<=223:
                assert source[1]==(self.base if self.negotiated_mux else self.base+1),source
                return
        raise AssertionError('No RTCP received')
    def close(self):
        self.sip.close();self.rtp.close()
        if self.rtcp is not self.rtp:self.rtcp.close()

def main(gateway,policies=None,muxoffers=None):
    policies=policies or ['no']*4;muxoffers=muxoffers or [False]*4
    backend=Backend();peers=[];process=None
    # Reserve one consecutive bank while checking it is unused, then release for PJSIP.
    # Stay below Linux's usual ephemeral range to avoid auto-bound peer sockets.
    for base in range(24000,30000,8):
        sockets=[]
        try:
            for port in range(base,base+8):
                s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);sockets.append(s);s.bind(('127.0.0.1',port))
            break
        except OSError:pass
        finally:
            for s in sockets:s.close()
    sip=udp();port=sip.getsockname()[1];sip.close()
    receivers=[udp() for _ in range(4)]
    config={'backend_host':'127.0.0.1','backend_port':backend.port,'sip_host':'127.0.0.1','sip_port':port,'media_host':'127.0.0.1','multicast_interface':'127.0.0.1','ptime_ms':20,
        'lines':[{'id':'line%d'%i,'loop_id':'loop%d'%i,'mode':'incoming_manual','extension':'line%d'%i,'rtp_port':base+2*i,'rtcp_mux':policies[i],'media_port':s.getsockname()[1]} for i,s in enumerate(receivers)]}
    for s in receivers:s.close()
    try:
        with tempfile.TemporaryDirectory(prefix='openvocs-fixed-ports-') as folder:
            path=os.path.join(folder,'config.json')
            with open(path,'w') as stream:json.dump(config,stream)
            with open(os.path.join(folder,'gateway.log'),'w+') as log:
                process=subprocess.Popen([os.path.abspath(gateway),'-c',path],stdout=log,stderr=log)
                try:
                    deadline=time.monotonic()+8
                    while not hasattr(backend,'connection') and time.monotonic()<deadline:time.sleep(.02)
                    assert hasattr(backend,'connection'),'Gateway did not connect'
                    while not backend.status()['registered'] and time.monotonic()<deadline:time.sleep(.02)
                    assert backend.status()['registered']
                    peers=[Peer(i,port,base+2*i,muxoffers[i]) for i in range(4)]
                    for i,policy in enumerate(policies):
                        if policy=='yes':
                            rejected=Peer(i,port,base+2*i)
                            try:rejected.invite(expected=488)
                            finally:rejected.close()
                    for round_number in range(3):
                        for peer in peers:peer.invite()
                        busy=Peer(0,port,base)
                        try:busy.invite(expected=486)
                        finally:busy.close()
                        for peer in peers:peer.audio()
                        state=backend.status();assert state['active_calls']==4,state
                        for peer in peers:
                            media=state['lines']['loop%d'%peer.index]['media'];actual=media['live']
                            mux=muxoffers[peer.index] and policies[peer.index]!='no'
                            assert actual['local_rtp']['port']==peer.base and actual['local_rtcp']['port']==peer.base+(not mux),actual
                            assert actual['rtcp_mux']==mux and peer.negotiated_mux==mux,actual
                            if not mux:assert actual['received_rtcp_from']['port']==peer.rtcp.getsockname()[1],actual
                            assert actual['codec']==peer.codec and actual['tx_ptime_ms']==20 and actual['rtp']['rx_packets']>0,actual
                            assert media['multicast']['host']=='239.255.252.%d'%(peer.index+1),media
                        print('FIXED_PAIRS_OK round=%d simultaneous_calls=4 ports=%d-%d codecs=PCMU,PCMA diagnostics=verified'%(round_number+1,base,base+7),flush=True)
                        for peer in peers:
                            if round_number==1:
                                call=state['lines']['loop%d'%peer.index]['call']
                                backend.request('control_call',{'loop':'loop%d'%peer.index,'call':call,'action':'hangup'});peer.receive_hangup()
                            else:peer.remote_hangup()
                            peer.verify_rtcp()
                    # Last call has been torn down; no stale live codec/transport is invented.
                    deadline=time.monotonic()+2
                    while backend.status()['active_calls'] and time.monotonic()<deadline:time.sleep(.02)
                    final=backend.status();assert final['active_calls']==0
                    assert all('live' not in line['media'] for line in final['lines'].values()),final
                except Exception:
                    log.flush();log.seek(0);print(log.read()[-6000:])
                    raise
    finally:
        backend.stop=True
        if process:
            process.send_signal(signal.SIGINT)
            try:process.wait(timeout=8)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        for peer in peers:peer.close()
        backend.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--gateway',required=True)
    main(parser.parse_args().gateway)
