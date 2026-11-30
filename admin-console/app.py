"""Independent configuration console with explicitly reviewed voice deployments."""
import asyncio
import ipaddress
import json
import secrets
import ssl
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import (create_engine, MetaData, Table, Column, String, Integer,
                        Boolean, JSON, ForeignKey, select, insert, update, delete)
from sqlalchemy.exc import IntegrityError
from websockets.asyncio.client import connect

ROOT = Path(__file__).parent
SETTINGS = json.loads((ROOT / '.local.json').read_text())
engine = create_engine(SETTINGS['database_url'], pool_pre_ping=True, hide_parameters=True)
metadata = MetaData()

# Field notation: text, int, bool, json, or a reference to another collection.
SCHEMA = {
 'domains': {'name':'text'},
 'projects': {'name':'text','domain_id':'domains'},
 'spacecraft': {'name':'text','project_id':'projects'},
 'users': {'name':'text','domain_id':'domains','project_id':'projects'},
 'roles': {'name':'text','domain_id':'domains','project_id':'projects'},
 'role_layouts': {'name':'text','role_id':'roles','positions':'json'},
 'domain_layouts': {'name':'text','domain_id':'domains','settings':'json'},
 'user_roles': {'user_id':'users','role_id':'roles'},
 'loops': {'name':'text','domain_id':'domains','project_id':'projects','multicast_ip':'text','multicast_port':'int'},
 'permissions': {'role_id':'roles','loop_id':'loops','listen':'bool','talk':'bool','sip_call':'bool','sip_answer':'bool','sip_end':'bool'},
 'profiles': {'name':'text','project_id':'projects','spacecraft_id':'spacecraft'},
 'profile_loops': {'profile_id':'profiles','loop_id':'loops'},
 'user_profiles': {'user_id':'users','profile_id':'profiles'},
 'role_profiles': {'role_id':'roles','profile_id':'profiles'},
 'layouts': {'name':'text','profile_id':'profiles','rows':'int','columns':'int'},
 'layout_items': {'layout_id':'layouts','loop_id':'loops','page':'int','row':'int','column':'int'},
 'nodes': {'name':'text','address':'text','websocket_url':'text','agent_url':'text'},
 'interfaces': {'node_id':'nodes','name':'text','address':'text','purpose':'text'},
 'services': {'node_id':'nodes','name':'text','kind':'text','enabled':'bool','desired_instances':'int','settings':'json'},
 'sip_gateways': {'name':'text','node_id':'nodes','backend_host':'text','backend_port':'int','sip_host':'text','sip_port':'int','ptime_ms':'int','media_host':'text','media_source_host':'text','multicast_interface':'text'},
 'sip_lines': {'name':'text','gateway_id':'sip_gateways','loop_id':'loops','mode':'text','enabled':'bool','extension':'text','target_uri':'text','media_port':'int','rtp_port':'int','rtcp_mux':'text','dial_timeout_seconds':'int','answer_timeout_seconds':'int','retry_delay_seconds':'int'},
 'alarm_rules': {'name':'text','node_id':'nodes','metric':'text','comparison':'text','threshold':'int','enabled':'bool'},
}
tables = {}
for name, fields in SCHEMA.items():
    cols = [Column('id', String(128), primary_key=True), Column('version', Integer, nullable=False, default=1)]
    for key, kind in fields.items():
        typ = {'int':Integer, 'bool':Boolean, 'json':JSON}.get(kind, String(512) if kind=='text' else String(128))
        args = [ForeignKey(f'adm_{kind}.id', ondelete='RESTRICT')] if kind in SCHEMA else []
        options={'server_default':'20'} if name=='sip_gateways' and key=='ptime_ms' else {'server_default':'no'} if name=='sip_lines' and key=='rtcp_mux' else {}
        cols.append(Column(key, typ, *args, nullable=True, **options))
    tables[name] = Table('adm_'+name, metadata, *cols)
audit = Table('adm_audit', metadata, Column('id',String(36),primary_key=True),
              Column('time',String(40)), Column('action',String(30)), Column('entity',String(80)),
              Column('entity_id',String(128)), Column('details',JSON))
revisions = Table('adm_revisions', metadata, Column('id',String(36),primary_key=True),
                  Column('time',String(40)), Column('snapshot',JSON))
sources = Table('adm_source_documents',metadata,Column('id',String(128),primary_key=True),
                Column('path',String(512),nullable=False),Column('imported_at',String(40)),
                Column('digest',String(64)),Column('document',JSON),Column('bindings',JSON))
credentials = Table('adm_user_credentials',metadata,
    Column('user_id',String(128),ForeignKey('adm_users.id',ondelete='CASCADE'),primary_key=True),
    Column('password',JSON,nullable=False))
import security
accounts,sessions=security.models(metadata)

def initialize():
    from db_migrations import require_current
    require_current(engine, metadata)

async def authorized(request:Request,x_admin_token: str = Header(default='')):
    if SETTINGS.get('bootstrap_enabled',True) and secrets.compare_digest(x_admin_token, SETTINGS['admin_token']):
        security.actor.set('bootstrap');security.role.set('admin');return
    user=security.current(engine,accounts,sessions,x_admin_token)
    security.actor.set(user['username']);security.role.set(user['role'])
    path=request.url.path
    if user['role']!='admin' and (path.startswith('/api/v1/admin/') or request.method not in ('GET','HEAD')):
        permitted=path=='/api/v1/auth/logout' or (user['role']=='operator' and (path.startswith('/api/v1/alarms/') and path.endswith('/ack') or path=='/api/v1/operations/sip'))
        if not permitted:raise HTTPException(403,'Administrator permission required')

app = FastAPI(title='OPENVOCS Administration', version='0.1.0')

@app.get('/api/v1/database/schema', dependencies=[Depends(authorized)])
def database_schema():
    from db_migrations import status
    return status(engine)

def collection(name):
    if name not in tables: raise HTTPException(404, 'Unknown collection')
    return tables[name]

def stamp(): return datetime.now(timezone.utc).isoformat()

def record(conn, action, name, identity, details):
    conn.execute(insert(audit).values(id=str(uuid.uuid4()),time=stamp(),action=action,
                                    entity=name,entity_id=identity,details={'actor':security.actor.get(),**details}))

def validate(name, data):
    allowed = set(SCHEMA[name]) | {'id','version'}
    if set(data)-allowed: raise HTTPException(422, 'Unknown fields: '+', '.join(set(data)-allowed))
    for key, value in data.items():
        if value is None: continue
        kind = 'int' if key=='version' else SCHEMA[name].get(key,'text')
        if kind=='int' and (type(value) is not int or value < 0): raise HTTPException(422, key+' must be a nonnegative integer')
        if kind=='bool' and type(value) is not bool: raise HTTPException(422,key+' must be boolean')
        if kind not in ('int','bool','json') and (not isinstance(value,str) or len(value)> (128 if key in ('id',) or kind in SCHEMA else 512)):
            raise HTTPException(422,'Invalid '+key)
        if ('port' in key and kind=='int') and not 1<=value<=65535: raise HTTPException(422,'Invalid port')
        if key in ('rows','columns','page','row','column','desired_instances') and value<1: raise HTTPException(422,key+' must be positive')
    if name=='loops' and data.get('multicast_ip'):
        try:
            if not ipaddress.IPv4Address(data['multicast_ip']).is_multicast: raise ValueError()
        except ValueError: raise HTTPException(422,'Expected an IPv4 multicast address')
    if name=='sip_lines' and 'mode' in data:
        if data.get('mode') not in ('incoming_auto','incoming_manual','outgoing_auto','outgoing_manual'):
            raise HTTPException(422,'Choose a supported SIP mode')
        if data.get('enabled'):
            if data['mode'].startswith('incoming') and not data.get('extension'): raise HTTPException(422,'Extension is required')
            if data['mode'].startswith('outgoing') and not str(data.get('target_uri','')).startswith('sip:'): raise HTTPException(422,'Explicit sip: target is required')

@app.get('/api/v1/schema', dependencies=[Depends(authorized)])
def schema(): return SCHEMA

@app.get('/api/v1/multicast/available', dependencies=[Depends(authorized)])
def multicast_available():
    t=tables['loops']
    with engine.connect() as c:
        used=set(c.execute(select(t.c.multicast_ip).where(t.c.multicast_ip.is_not(None))).scalars())
    addresses=[f'239.2.0.{i}' for i in range(1,101) if f'239.2.0.{i}' not in used]
    return {'range_start':'239.2.0.1','range_end':'239.2.0.100',
            'addresses':addresses,'suggested':addresses[0] if addresses else None}

@app.get('/api/v1/entities/{name}', dependencies=[Depends(authorized)])
def listing(name: str):
    with engine.connect() as c: return [dict(r) for r in c.execute(select(collection(name))).mappings()]

@app.post('/api/v1/entities/{name}', dependencies=[Depends(authorized)], status_code=201)
def create(name: str, data: dict):
    t=collection(name); validate(name,data)
    from validation import validate_values,validate_relations
    validate_values(name,data)
    data={**data,'id':data.get('id') or str(uuid.uuid4()),'version':1}
    try:
        with engine.begin() as c:
            validate_relations(c,tables,name,data)
            c.execute(insert(t).values(**data));record(c,'create',name,data['id'],data)
    except IntegrityError: raise HTTPException(409,'Duplicate ID or invalid reference')
    return data

@app.put('/api/v1/entities/{name}/{identity}', dependencies=[Depends(authorized)])
def edit(name: str, identity: str, data: dict):
    t=collection(name);validate(name,data)
    from validation import validate_values,validate_relations
    expected=data.get('version')
    if type(expected) is not int: raise HTTPException(422,'Version is required')
    if data.get('id',identity)!=identity: raise HTTPException(422,'IDs cannot be renamed')
    data={k:v for k,v in data.items() if k not in ('id','version')}
    try:
        with engine.begin() as c:
            old=c.execute(select(t).where(t.c.id==identity)).mappings().first()
            if not old: raise HTTPException(404,'Not found')
            validate(name,{**dict(old),**data})
            validate_values(name,{**dict(old),**data})
            validate_relations(c,tables,name,{**dict(old),**data},identity)
            changed=c.execute(update(t).where(t.c.id==identity,t.c.version==expected).values(**data,version=expected+1))
            if changed.rowcount!=1: raise HTTPException(409,'Configuration changed; reload before saving')
            record(c,'update',name,identity,{'before':dict(old),'changes':data})
    except IntegrityError: raise HTTPException(409,'Invalid reference')
    return {'id':identity,**data,'version':expected+1}

@app.delete('/api/v1/entities/{name}/{identity}', dependencies=[Depends(authorized)])
def remove(name: str, identity: str, version: int):
    t=collection(name)
    try:
        with engine.begin() as c:
            old=c.execute(select(t).where(t.c.id==identity)).mappings().first()
            if not old: raise HTTPException(404,'Not found')
            changed=c.execute(delete(t).where(t.c.id==identity,t.c.version==version))
            if changed.rowcount!=1: raise HTTPException(409,'Configuration changed; reload before deleting')
            record(c,'delete',name,identity,dict(old))
    except IntegrityError: raise HTTPException(409,'Referenced by another configuration; remove its references first')
    return {'ok':True}

@app.get('/api/v1/audit', dependencies=[Depends(authorized)])
def events():
    with engine.connect() as c: return [dict(r) for r in c.execute(select(audit).order_by(audit.c.time.desc()).limit(200)).mappings()]

@app.post('/api/v1/users/{identity}/password', dependencies=[Depends(authorized)])
def password_change(identity: str, data: dict):
    import hashlib,base64
    from sqlalchemy import delete
    password=data.get('password')
    if not isinstance(password,str) or not 8<=len(password)<=1024:
        raise HTTPException(422,'Password must contain 8–1024 characters')
    # ASCII random salt has no NUL, matching OPENVOCS strlen-based salt handling.
    salt=secrets.token_urlsafe(32).encode();iterations=60000
    hashed=hashlib.pbkdf2_hmac('sha3_512',password.encode(),salt,iterations,64)
    encoded={'salt':base64.b64encode(salt).decode(),'hash':base64.b64encode(hashed).decode(),'workfactor':iterations}
    with engine.begin() as c:
        if not c.execute(select(tables['users'].c.id).where(tables['users'].c.id==identity).with_for_update()).first():raise HTTPException(404,'User not found')
        c.execute(delete(credentials).where(credentials.c.user_id==identity))
        c.execute(insert(credentials).values(user_id=identity,password=encoded))
        record(c,'password_changed','users',identity,{'configured':True})
    return {'ok':True,'deployed':False}

@app.post('/api/v1/revisions', dependencies=[Depends(authorized)])
def snapshot():
    identity=str(uuid.uuid4())
    with engine.begin() as c:
        data={n:[dict(r) for r in c.execute(select(t)).mappings()] for n,t in tables.items()}
        native_sources=[dict(r) for r in c.execute(select(sources)).mappings()]
        secret_credentials=[dict(r) for r in c.execute(select(credentials)).mappings()]
        c.execute(insert(revisions).values(id=identity,time=stamp(),snapshot={'collections':data,'native_sources':native_sources,'credentials':secret_credentials}))
        record(c,'snapshot','revisions',identity,{'collections':len(data)})
    return {'id':identity,'configuration':data,'deployed':False}

async def rpc(ws, event, parameter=None, client=None):
    from voice_protocol import event_name, response_data
    protocol=SETTINGS.get('openvocs',{}).get('protocol','legacy')
    identity=str(uuid.uuid4())
    await ws.send(json.dumps({'event':event_name(event,protocol),'uuid':identity,'client':client,'parameter':parameter or {}}))
    async with asyncio.timeout(8):
        while True:
            reply=json.loads(await ws.recv())
            if reply.get('uuid')==identity:
                if reply.get('error'): raise ValueError(str(reply['error'].get('description','OPENVOCS request failed')))
                return response_data(event,reply.get('response',{}),protocol)

@app.get('/api/v1/monitor', dependencies=[Depends(authorized)])
async def monitor():
    cfg=SETTINGS.get('openvocs')
    result={'time':stamp(),'available':False,'system_metrics':None}
    if not cfg: return {**result,'error':'OPENVOCS connection is not configured'}
    tls=ssl.create_default_context(cafile=cfg.get('ca_file'))
    if cfg.get('allow_self_signed',False): tls.check_hostname=False;tls.verify_mode=ssl.CERT_NONE
    try:
        transport = {'host':cfg['connect_host'],'port':cfg['connect_port']} if cfg.get('connect_host') else {}
        async with connect(cfg['url'],ssl=tls,open_timeout=5,proxy=None,**transport) as ws:
            client=str(uuid.uuid4())
            await rpc(ws,'login',{'user':cfg['user'],'password':cfg['password']},client)
            result['available']=True
            for key,event in [('mixers','state_mixer'),('clients','get_clients'),('sip','list_sip_status')]:
                try:
                    if key=='sip':
                        if not cfg.get('control_role'):raise ValueError('Configure a permitted control role to read SIP status')
                        await rpc(ws,'authorize',{'role':cfg['control_role']},client)
                    result[key]=await rpc(ws,event,client=client)
                except ValueError as e: result[key]={'error':str(e)}
    except Exception as e: result.update(available=False,error=type(e).__name__+': '+str(e))
    return result

@app.get('/health')
def health():
    with engine.connect() as c: c.execute(select(1))
    return {'ok':True,'version':'0.1.0'}

@app.get('/api/v1/native/preview', dependencies=[Depends(authorized)])
def native_preview():
    from native import export_documents
    with engine.connect() as c:
        _,report=export_documents(c)
    return report

@app.post('/api/v1/native/export', dependencies=[Depends(authorized)])
def native_export():
    import io,zipfile
    from native import export_documents
    with engine.begin() as c:
        docs,report=export_documents(c)
        if not report['valid']:raise HTTPException(409,report)
        record(c,'native_export','sources','silo1',{'files':report['files']})
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w',zipfile.ZIP_DEFLATED) as z:
        for path,doc in docs.items():z.writestr(path,json.dumps(doc,indent=2,ensure_ascii=False)+'\n')
        removed=[f['path'] for f in report['files'] if f.get('removed')]
        if removed:z.writestr('_deployment_manifest.json',json.dumps({'deleted_files':removed}))
    return Response(data.getvalue(),media_type='application/zip',headers={
        'Content-Disposition':'attachment; filename="openvocs-configuration.zip"','Cache-Control':'no-store'})

app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
@app.get('/')
def index(): return FileResponse(ROOT/'static/index.html')

import sys
security.routes(app,authorized,sys.modules[__name__])
import monitoring,profiles,deployment
monitor_samples,alarms,alarm_events=monitoring.models(metadata)
deployments=deployment.models(metadata)
monitoring.routes(app,authorized,sys.modules[__name__])
profiles.routes(app,authorized,sys.modules[__name__])
deployment.routes(app,authorized,sys.modules[__name__])

@app.post('/api/v1/operations/sip',dependencies=[Depends(authorized)])
async def sip_operation(data:dict):
    action=data.get('action');loop=data.get('loop')
    if action not in ('call','answer','reject','hangup','cancel') or not isinstance(loop,str):raise HTTPException(422,'Invalid SIP action')
    if action=='call':event='call';params={'loop':loop,'destination':'configured'}
    else:
        if not data.get('call'):raise HTTPException(422,'Call ID required')
        event='sip_action';params={'loop':loop,'call':data['call'],'action':action}
    result=await deployment.voice(sys.modules[__name__],event,params)
    with engine.begin() as c:record(c,'sip_'+action,'loops',loop,{'call':data.get('call')})
    return result

from contextlib import asynccontextmanager
@asynccontextmanager
async def lifespan(application):
    initialize()
    with engine.begin() as c:
        c.execute(update(deployments).where(deployments.c.state.in_(['applying','verifying','rolling_back'])).values(state='recovery_required'))
    async def poll():
        while True:
            try:await monitoring.collect(sys.modules[__name__])
            except Exception:
                import logging
                logging.getLogger('admin.monitor').exception('Monitoring collection failed')
            await asyncio.sleep(30)
    task=asyncio.create_task(poll()) if SETTINGS.get('agents') and engine.dialect.name!='sqlite' else None
    try:yield
    finally:
        if task:
            task.cancel()
            try:await task
            except asyncio.CancelledError:pass
app.router.lifespan_context=lifespan
