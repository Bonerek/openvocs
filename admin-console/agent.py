"""Linux host agent. Python 3.6+, standard library only; fixed service allowlist."""
import argparse,hashlib,json,os,pathlib,secrets,shutil,subprocess,threading,time,uuid
from http.server import HTTPServer,BaseHTTPRequestHandler
from socketserver import ThreadingMixIn

UNITS=['openvocs-main','openvocs-ice','openvocs-vad','openvocs-sip']
LOCK=threading.RLock();SAMPLES={};CONFIG={}

def sha(doc):return hashlib.sha256(json.dumps(doc,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def unit_allowed(unit):
    import re
    return unit in UNITS or bool(re.fullmatch(r'openvocs-mixer@[1-9][0-9]*',unit)) or bool(re.fullmatch(r'openvocs-sip@[A-Za-z0-9][A-Za-z0-9_.-]*',unit))
def command(args):return subprocess.check_output(args,stderr=subprocess.STDOUT,universal_newlines=True,timeout=20)
def target(name):
    parts=pathlib.PurePosixPath(name).parts
    if not parts or '..' in parts or name.startswith('/'):raise ValueError('Invalid target path')
    if name=='mission_profiles.json':root=pathlib.Path(CONFIG['webroot'])
    else:
        import re
        if name not in ('vocs.json','ice.json','mixer.json','vad.json','sip.json') and not (name.startswith('db/auth/') and name.endswith('/config.json')) and not re.fullmatch(r'gateways/[A-Za-z0-9_.-]+/sip.json',name):raise ValueError('Target not allowlisted')
        root=pathlib.Path(CONFIG['runtime'])
    resolved=(root/name).resolve()
    if os.path.commonpath([str(root.resolve()),str(resolved)])!=str(root.resolve()):raise ValueError('Target leaves configured root')
    return resolved
def atomic(path,content):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.parent/('.admin-'+str(uuid.uuid4()))
    try:
        fd=os.open(str(tmp),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as f:f.write(content);f.flush();os.fsync(f.fileno())
        reference=path if path.exists() else pathlib.Path(CONFIG['webroot'] if str(path).startswith(CONFIG['webroot']+os.sep) else CONFIG['runtime'])
        st=reference.stat();os.chown(str(tmp),st.st_uid,st.st_gid)
        if path.exists():os.chmod(str(tmp),st.st_mode & 0o777)
        os.replace(str(tmp),str(path))
    finally:
        if tmp.exists():tmp.unlink()
def job_dir(identity):
    if str(uuid.UUID(identity))!=identity:raise ValueError('Invalid job ID')
    return pathlib.Path(CONFIG['storage'])/identity
def stage(data):
    files=data.get('files',{});restarts=data.get('restarts',[])
    if not files:raise ValueError('No files to apply')
    for unit in restarts+data.get('stops',[]):
        if not unit_allowed(unit):raise ValueError('Service not allowlisted')
    for name,item in files.items():
        path=target(name);current=json.loads(path.read_text()) if path.exists() else None
        if (sha(current) if current is not None else None)!=item.get('expected'):raise ValueError('Configuration drift: '+name)
        content=item.get('content')
        if content is not None and not isinstance(content,dict):raise ValueError('Configuration must be an object')
    identity=str(uuid.uuid4());folder=job_dir(identity);folder.mkdir(parents=True,mode=0o700)
    atomic(folder/'request.json',json.dumps(data).encode())
    return {'id':identity,'state':'staged'}
def rollback(identity):
    folder=job_dir(identity);backup=json.loads((folder/'backup.json').read_text())
    import base64
    request=json.loads((folder/'request.json').read_text())
    for name,content in backup.items():
        path=target(name);current=json.loads(path.read_text()) if path.exists() else None
        before=json.loads(base64.b64decode(content)) if content is not None else None
        after=request['files'][name]['content']
        if current!=before and current!=after:raise ValueError('Rollback would overwrite external changes: '+name)
    for name,content in backup.items():
        path=target(name)
        if content is None:
            if path.exists():path.unlink()
        else:atomic(path,base64.b64decode(content))
    states=json.loads((folder/'service_states.json').read_text()) if (folder/'service_states.json').exists() else {}
    for unit in set(request.get('restarts',[])+request.get('stops',[])):
        command(['systemctl','restart' if states.get(unit,'active')=='active' else 'stop',unit])
    atomic(folder/'result.json',json.dumps({'state':'rolled_back'}).encode())
    return {'id':identity,'state':'rolled_back','service_states':states}
def apply(identity):
    import base64
    folder=job_dir(identity);data=json.loads((folder/'request.json').read_text())
    if (folder/'result.json').exists():return json.loads((folder/'result.json').read_text())
    backup={}
    for name,item in data['files'].items():
        path=target(name);current=json.loads(path.read_text()) if path.exists() else None
        if (sha(current) if current is not None else None)!=item.get('expected'):raise ValueError('Configuration drift: '+name)
        backup[name]=base64.b64encode(path.read_bytes()).decode() if path.exists() else None
    atomic(folder/'backup.json',json.dumps(backup).encode())
    units=set(data.get('restarts',[])+data.get('stops',[]))
    states={unit:command(['systemctl','show',unit,'--property=ActiveState','--value']).strip() for unit in units}
    atomic(folder/'service_states.json',json.dumps(states).encode())
    try:
        for unit in data.get('stops',[]):command(['systemctl','stop',unit])
        for name,item in data['files'].items():
            path=target(name)
            if item['content'] is None:
                if path.exists():path.unlink()
            else:atomic(path,(json.dumps(item['content'],indent=2)+'\n').encode())
        for unit in data.get('restarts',[]):command(['systemctl','restart',unit])
        for name,item in data['files'].items():
            path=target(name)
            if item['content'] is None:
                if path.exists():raise ValueError('Deletion verification failed')
            elif sha(json.loads(path.read_text()))!=sha(item['content']):raise ValueError('Verification failed')
        result={'id':identity,'state':'applied','restarts':data.get('restarts',[])}
        atomic(folder/'result.json',json.dumps(result).encode());return result
    except Exception:
        rollback(identity);raise
def metrics():
    now=time.time();memory={}
    for line in pathlib.Path('/proc/meminfo').read_text().splitlines():
        k,v=line.split(':',1);memory[k]=int(v.strip().split()[0])*1024
    cpu=[int(v) for v in pathlib.Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
    old=SAMPLES.get('cpu');total=sum(cpu);idle=cpu[3]+cpu[4]
    usage=100*(1-(idle-old[1])/max(1,total-old[0])) if old else None;SAMPLES['cpu']=(total,idle)
    gateway_units=['openvocs-sip@'+p.parent.name for p in pathlib.Path(CONFIG['runtime']).glob('gateways/*/sip.json') if unit_allowed('openvocs-sip@'+p.parent.name)]
    units=UNITS+gateway_units+['openvocs-mixer@'+str(i) for i in range(1,CONFIG.get('mixer_limit',128)+1)]
    raw=command(['systemctl','show','--property=Id,ActiveState,SubState,MainPID,NRestarts']+units)
    services=[]
    for block in raw.strip().split('\n\n'):
        fields=dict(line.split('=',1) for line in block.splitlines() if '=' in line)
        if fields.get('MainPID','0')!='0' or fields.get('Id','').replace('.service','') in UNITS+gateway_units:
            fields['cpu_percent']=None;fields['memory_bytes']=None
            try:
                pid=fields['MainPID'];raw=pathlib.Path('/proc/'+pid+'/stat').read_text();parts=raw[raw.rfind(')')+2:].split();ticks=int(parts[11])+int(parts[12]);identity=pid+'-'+parts[19];last=SAMPLES.get(identity)
                fields['cpu_percent']=100*(ticks-last[0])/os.sysconf('SC_CLK_TCK')/max(.001,now-last[1]) if last else None
                fields['memory_bytes']=int(parts[21])*os.sysconf('SC_PAGE_SIZE');SAMPLES[identity]=(ticks,now)
            except (OSError,ValueError,KeyError,IndexError):pass
            services.append(fields)
    disk=shutil.disk_usage(CONFIG['runtime']);net={}
    for line in pathlib.Path('/proc/net/dev').read_text().splitlines()[2:]:
        name,values=line.split(':');v=values.split();net[name.strip()]={'rx_bytes':int(v[0]),'tx_bytes':int(v[8]),'rx_errors':int(v[2]),'tx_errors':int(v[10])}
    return {'time':now,'hostname':os.uname().nodename,'cpu_percent':usage,'load':list(os.getloadavg()),
        'memory_total':memory['MemTotal'],'memory_available':memory.get('MemAvailable',memory.get('MemFree')),
        'disk_total':disk.total,'disk_free':disk.free,'network':net,'services':services,
        'uptime_seconds':float(pathlib.Path('/proc/uptime').read_text().split()[0])}
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def handle_request(self):
        try:
            if not secrets.compare_digest(self.headers.get('Authorization',''),'Bearer '+CONFIG['token']):self.send_error(401);return
            with LOCK:
                path=self.path.split('?')[0]
                if self.command=='GET' and path=='/metrics':result=metrics()
                elif self.command=='GET' and path=='/digests':
                    root=pathlib.Path(CONFIG['runtime']);files=list(root.glob('*.json'))+list((root/'db/auth').glob('**/config.json'))+list(root.glob('gateways/*/sip.json'))
                    result={str(f.relative_to(root)).replace(os.sep,'/'):sha(json.loads(f.read_text())) for f in files}
                    profile=target('mission_profiles.json')
                    if profile.exists():result['mission_profiles.json']=sha(json.loads(profile.read_text()))
                elif self.command=='GET' and path.startswith('/logs/'):
                    unit=path.split('/')[-1]
                    if not unit_allowed(unit):raise ValueError('Unknown service')
                    result={'unit':unit,'text':command(['journalctl','-u',unit,'-n','100','--no-pager'])}
                elif self.command=='POST':
                    length=int(self.headers.get('Content-Length','0'))
                    if length>8*1024*1024:raise ValueError('Request too large')
                    data=json.loads(self.rfile.read(length) or b'{}')
                    if path=='/stage':result=stage(data)
                    elif path=='/apply':result=apply(data['id'])
                    elif path=='/rollback':result=rollback(data['id'])
                    elif path=='/service':
                        unit=data.get('unit');action=data.get('action')
                        if not unit_allowed(unit) or action not in ('start','stop','restart'):raise ValueError('Unsupported service operation')
                        command(['systemctl',action,unit]);result={'ok':True,'unit':unit,'action':action}
                    elif path=='/mixers':
                        count=data.get('count')
                        if type(count) is not int or not 1<=count<=CONFIG.get('mixer_limit',128):raise ValueError('Invalid mixer count')
                        current=[unit for unit in command(['systemctl','list-units','--state=active','--plain','--no-legend','openvocs-mixer@*.service']).splitlines() if unit.strip()]
                        existing={int(line.split()[0].split('@')[1].split('.')[0]) for line in current}
                        if any(i>count for i in existing) and not data.get('confirm_stop'):raise ValueError('Stopping mixer processes requires explicit confirmation')
                        for i in range(1,count+1):command(['systemctl','start','openvocs-mixer@'+str(i)])
                        for i in existing:
                            if i>count:command(['systemctl','stop','openvocs-mixer@'+str(i)])
                        result={'ok':True,'count':count}
                    else:raise ValueError('Unknown operation')
                else:raise ValueError('Unknown operation')
            body=json.dumps(result).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        except Exception as error:
            body=json.dumps({'error':str(error)}).encode();self.send_response(409);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    do_GET=handle_request
    do_POST=handle_request
class Server(ThreadingMixIn,HTTPServer):daemon_threads=True
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--config',required=True);args=parser.parse_args();CONFIG.update(json.loads(pathlib.Path(args.config).read_text()))
    Server((CONFIG.get('host','127.0.0.1'),CONFIG.get('port',10080)),Handler).serve_forever()
