"""Frozen deployment plans with drift checks, agent backups and rollback."""
import asyncio,json,ssl,uuid,time
from sqlalchemy import Table,Column,String,Integer,JSON,select,insert,update
from fastapi import Depends,HTTPException
from websockets.asyncio.client import connect
from native import export_documents,digest
from monitoring import agent
from profiles import manifest

def models(metadata):
    return Table('adm_deployments',metadata,Column('id',String(36),primary_key=True),Column('node_id',String(128)),Column('created_at',Integer),Column('state',String(40)),Column('actor',String(128)),Column('plan',JSON),Column('events',JSON))

def public(row):return {k:row[k] for k in ('id','node_id','created_at','state','actor','events')}
def changes(before,after,prefix=''):
    if before==after:return []
    if any(k in prefix.lower().split('/') for k in ('password','hash','salt','token','secret')):return [{'path':prefix,'before':'<redacted>','after':'<redacted>'}]
    if isinstance(before,dict) and isinstance(after,dict):
        return [change for key in sorted(set(before)|set(after)) for change in changes(before.get(key),after.get(key),prefix+'/'+key)]
    def redact(value):
        if isinstance(value,dict):return {k:'<redacted>' if k.lower() in ('password','hash','salt','token','secret') else redact(v) for k,v in value.items()}
        if isinstance(value,list):return [redact(v) for v in value]
        return value
    return [{'path':prefix,'before':redact(before),'after':redact(after)}]

async def voice(env,event,parameter=None):
    cfg=env.SETTINGS['openvocs'];tls=ssl.create_default_context(cafile=cfg.get('ca_file'))
    if cfg.get('allow_self_signed'):tls.check_hostname=False;tls.verify_mode=ssl.CERT_NONE
    transport={'host':cfg['connect_host'],'port':cfg['connect_port']} if cfg.get('connect_host') else {}
    async with connect(cfg['url'],ssl=tls,proxy=None,open_timeout=8,**transport) as ws:
        client=str(uuid.uuid4());await env.rpc(ws,'login',{'user':cfg['user'],'password':cfg['password']},client)
        if event in ('call','sip_action'):
            role=cfg.get('control_role')
            if not role:raise HTTPException(409,'A permitted OPENVOCS control role must be configured')
            await env.rpc(ws,'authorize',{'role':role},client)
        return await env.rpc(ws,event,parameter,client)

async def verify_auth(env,documents):
    """Check the loaded public model, not just the JSON written to disk."""
    for path,wanted in documents.items():
        if not path.startswith('db/auth/'):continue
        kind='project' if len(path.split('/'))==5 else 'domain'
        result=(await voice(env,'get',{'type':kind,'id':wanted['id']})).get('result',{})
        for collection in ('users','roles','loops'):
            if set(result.get(collection,{}))!=set(wanted.get(collection,{})):
                raise ValueError('Loaded '+collection+' differ from the plan: '+path)
        for lid,loop in wanted.get('loops',{}).items():
            loaded=result['loops'][lid]
            if any(loaded.get('multicast',{}).get(k)!=loop.get('multicast',{}).get(k) for k in ('host','port')) or loaded.get('roles',{})!=loop.get('roles',{}) or ('name' in loop and loaded.get('name')!=loop['name']):
                raise ValueError('Loaded loop differs from the plan: '+lid)

def routes(app,authorized,env):
    @app.post('/api/v1/deployments/plan',dependencies=[Depends(authorized)])
    async def plan(data:dict):
        from security import actor
        node=data.get('node_id','silo1')
        with env.engine.connect() as c:
            docs,report=export_documents(c)
            if not report['valid']:raise HTTPException(409,report)
            profile_doc=manifest(c,env.tables)
            originals={r['path']:r['document'] for r in c.execute(select(env.sources)).mappings()}
        native_docs={path:doc for path,doc in docs.items() if (path.startswith('nodes/'+node+'/') or (not path.startswith('nodes/') and node==env.SETTINGS.get('voice_node','silo1')))}
        previous_docs={path:doc for path,doc in originals.items() if (path.startswith('nodes/'+node+'/') or (not path.startswith('nodes/') and node==env.SETTINGS.get('voice_node','silo1')))}
        files={};diff=[];restarts=set();stops=set();auth=False
        for item in report['files']:
            if not item['changed']:continue
            path=item['path'];target=path
            if path.startswith('nodes/'):
                if not path.startswith('nodes/'+node+'/'):continue
                target=path[len('nodes/'+node+'/'):]
            elif node!=env.SETTINGS.get('voice_node','silo1'):continue
            files[target]={'expected':item['original_digest'],'content':docs.get(path)}
            diff.extend(changes(originals.get(path),docs.get(path),path))
            if path.startswith('db/auth/'):auth=True
            elif target=='vocs.json':restarts.add('openvocs-main')
            elif target=='ice.json':restarts.add('openvocs-ice')
            elif target=='vad.json':restarts.add('openvocs-vad')
            elif target.endswith('sip.json'):
                unit='openvocs-sip' if target=='sip.json' else 'openvocs-sip@'+target.split('/')[1]
                (restarts if docs.get(path) is not None else stops).add(unit)
            elif target=='mixer.json':
                metrics=await agent(env,node,'/metrics')
                restarts.update(s['Id'].removesuffix('.service') for s in metrics['services'] if s.get('Id','').startswith('openvocs-mixer@') and s.get('ActiveState')=='active')
        if node==env.SETTINGS.get('voice_node','silo1') and env.SETTINGS.get('profiles_enabled',True):
            current=await agent(env,node,'/digests');wanted=digest(profile_doc)
            if current.get('mission_profiles.json')!=wanted:
                files['mission_profiles.json']={'expected':current.get('mission_profiles.json'),'content':profile_doc}
                diff.append({'path':'mission_profiles.json','before':'Current presentation manifest','after':{'profiles':len(profile_doc['profiles'])}})
        if not files:raise HTTPException(409,'No pending changes for this node')
        remote=await agent(env,node,'/stage','POST',{'files':files,'restarts':sorted(restarts),'stops':sorted(stops)})
        identity=str(uuid.uuid4());payload={'files':files,'restarts':sorted(restarts),'stops':sorted(stops),'auth_reload':auth,'remote_id':remote['id'],'digest':digest({'files':files,'restarts':sorted(restarts),'stops':sorted(stops),'auth_reload':auth}),'diff':diff,'native_documents':native_docs,'previous_documents':previous_docs}
        with env.engine.begin() as c:
            c.execute(insert(env.deployments).values(id=identity,node_id=node,created_at=int(time.time()),state='planned',actor=actor.get(),plan=payload,events=[{'step':'staged','time':env.stamp()}]))
            env.record(c,'plan','deployments',identity,{'node':node,'files':list(files),'restarts':sorted(restarts)})
        return {'id':identity,'state':'planned','digest':payload['digest'],'files':list(files),'restarts':payload['restarts'],'stops':payload['stops'],'auth_reload':auth,'diff':diff}
    @app.get('/api/v1/deployments',dependencies=[Depends(authorized)])
    def listing():
        with env.engine.connect() as c:return [public(r) for r in c.execute(select(env.deployments).order_by(env.deployments.c.created_at.desc()).limit(100)).mappings()]
    @app.get('/api/v1/deployments/{identity}',dependencies=[Depends(authorized)])
    def detail(identity:str):
        with env.engine.connect() as c:r=c.execute(select(env.deployments).where(env.deployments.c.id==identity)).mappings().first()
        if not r:raise HTTPException(404,'Deployment not found')
        return {**public(r),'digest':r['plan']['digest'],'diff':r['plan']['diff'],'files':list(r['plan']['files']),'restarts':r['plan']['restarts'],'stops':r['plan'].get('stops',[])}
    async def execute(identity,data,undo=False):
        with env.engine.begin() as c:
            row=c.execute(select(env.deployments).where(env.deployments.c.id==identity).with_for_update()).mappings().first()
            if not row:raise HTTPException(404,'Deployment not found')
            payload=row['plan']
            if data.get('digest')!=payload['digest']:raise HTTPException(409,'Explicit confirmation of the displayed plan is required')
            allowed=('applied','failed','recovery_required') if undo else ('planned',)
            if row['state'] not in allowed:raise HTTPException(409,'Deployment cannot be run in its current state')
            if undo and c.execute(select(env.deployments.c.id).where(env.deployments.c.node_id==row['node_id'],env.deployments.c.state=='applied',env.deployments.c.created_at>=row['created_at'],env.deployments.c.id!=identity)).first():raise HTTPException(409,'A newer deployment is active; restore that deployment first')
            c.execute(update(env.deployments).where(env.deployments.c.id==identity).values(state='rolling_back' if undo else 'applying'))
        events=list(row['events']);node=row['node_id']
        def save(state,step):
            events.append({'step':step,'time':env.stamp()})
            with env.engine.begin() as c:c.execute(update(env.deployments).where(env.deployments.c.id==identity).values(state=state,events=events))
        try:
            result=await agent(env,node,'/rollback' if undo else '/apply','POST',{'id':payload['remote_id']})
            save('verifying','Files restored' if undo else 'Files applied')
            if payload['auth_reload'] and 'openvocs-main' not in payload['restarts']:
                await voice(env,'load');save('verifying','OPENVOCS database reloaded through WebSocket')
            target_documents=payload['previous_documents'] if undo else payload['native_documents']
            if payload['auth_reload']:
                await verify_auth(env,target_documents);save('verifying','Loaded loops and assignments verified through WebSocket')
            # Agent verifies file digests; service health is checked separately.
            host=await agent(env,node,'/metrics')
            for unit in set(payload['restarts']+payload.get('stops',[])):
                status=next((s for s in host['services'] if s['Id'].removesuffix('.service')==unit),None)
                expected=result.get('service_states',{}).get(unit,'active') if undo else ('inactive' if unit in payload.get('stops',[]) else 'active')
                active=status is not None and status['ActiveState']=='active'
                if active!=(expected=='active'):raise ValueError('Unexpected service activity after deployment: '+unit)
            state='rolled_back' if undo else 'applied';save(state,'Verification complete')
            from native import import_documents
            with env.engine.begin() as c:
                # Rebase only the native baseline, never overwrite newer draft edits.
                old_paths=set(payload['native_documents'])|set(payload['previous_documents'])
                c.execute(env.sources.delete().where(env.sources.c.id.in_(old_paths)))
                import_documents(c,payload['previous_documents'] if undo else payload['native_documents'],populate=False)
                env.record(c,state,'deployments',identity,{'node':node})
            return {'id':identity,'state':state,'events':events}
        except Exception as error:
            save('failed','Activation failed: '+str(error))
            if not undo:
                try:
                    await agent(env,node,'/rollback','POST',{'id':payload['remote_id']})
                    if payload['auth_reload'] and 'openvocs-main' not in payload['restarts']:await voice(env,'load')
                    save('rolled_back','Original configuration restored after failure')
                except Exception as recovery:save('recovery_required','Rollback failed: '+str(recovery))
            raise HTTPException(409,{'state':events[-1]['step'],'events':events})
    @app.post('/api/v1/deployments/{identity}/apply',dependencies=[Depends(authorized)])
    async def apply(identity:str,data:dict):return await asyncio.shield(execute(identity,data))
    @app.post('/api/v1/deployments/{identity}/rollback',dependencies=[Depends(authorized)])
    async def rollback(identity:str,data:dict):return await asyncio.shield(execute(identity,data,True))
