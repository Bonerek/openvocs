"""Periodic host/voice monitoring, retained history and acknowledged alarms."""
import asyncio,time,uuid
from sqlalchemy import Table,Column,String,Integer,JSON,Boolean,Index,select,insert,delete,update
from fastapi import Depends,HTTPException
import httpx

def models(metadata):
    samples=Table('adm_monitor_samples',metadata,Column('id',String(36),primary_key=True),Column('node_id',String(128),index=True),Column('sampled_at',Integer,index=True),Column('payload',JSON))
    alarms=Table('adm_alarms',metadata,Column('id',String(128),primary_key=True),Column('node_id',String(128)),Column('rule_id',String(128)),Column('name',String(256)),Column('active',Boolean),Column('acknowledged',Boolean),Column('first_seen',Integer),Column('last_seen',Integer),Column('value',JSON))
    events=Table('adm_alarm_events',metadata,Column('id',String(36),primary_key=True),Column('alarm_id',String(128)),Column('time',Integer,index=True),Column('action',String(20)),Column('actor',String(128)))
    return samples,alarms,events

async def agent(env,node,path,method='GET',data=None):
    cfg=env.SETTINGS.get('agents',{}).get(node)
    if not cfg:raise HTTPException(409,'Agent is not configured for this node')
    async with httpx.AsyncClient(timeout=10 if method=='GET' else 90) as c:
        r=await c.request(method,cfg['url'].rstrip('/')+path,headers={'Authorization':'Bearer '+cfg['token']},json=data)
    if r.status_code!=200:raise HTTPException(409,r.json().get('error','Agent operation failed'))
    return r.json()

def store(env,node,payload):
    now=int(time.time());m=payload.get('host') or {};v=payload.get('voice') or {};mix=v.get('mixers') or {}
    values={'cpu_percent':m.get('cpu_percent'),'disk_free_percent':100*m['disk_free']/m['disk_total'] if m.get('disk_total') else None,
            'memory_used_percent':100*(1-m['memory_available']/m['memory_total']) if m.get('memory_total') else None,
            'mixers_free':mix['mixer']-mix['used'] if isinstance(mix.get('mixer'),int) and isinstance(mix.get('used'),int) else None,
            'agent_available':int('host' in payload),'voice_available':int(v.get('available',False))}
    payload['values']=values
    with env.engine.begin() as c:
        c.execute(insert(env.monitor_samples).values(id=str(uuid.uuid4()),node_id=node,sampled_at=now,payload=payload))
        c.execute(delete(env.monitor_samples).where(env.monitor_samples.c.sampled_at<now-7*86400))
        rules=c.execute(select(env.tables['alarm_rules']).where(env.tables['alarm_rules'].c.node_id==node,env.tables['alarm_rules'].c.enabled==True)).mappings()
        for rule in rules:
            value=values.get(rule['metric']);identity=rule['id'];previous=c.execute(select(env.alarms).where(env.alarms.c.id==identity)).mappings().first()
            if value is None:continue
            active={'gt':value>rule['threshold'],'lt':value<rule['threshold'],'eq':value==rule['threshold']}.get(rule['comparison'])
            if active is None:continue
            changed=previous is None or bool(previous['active'])!=active
            if previous:
                c.execute(update(env.alarms).where(env.alarms.c.id==identity).values(active=active,last_seen=now,value=value,acknowledged=False if changed and active else previous['acknowledged']))
            elif active:c.execute(insert(env.alarms).values(id=identity,node_id=node,rule_id=identity,name=rule['name'],active=True,acknowledged=False,first_seen=now,last_seen=now,value=value))
            if changed and (active or previous):c.execute(insert(env.alarm_events).values(id=str(uuid.uuid4()),alarm_id=identity,time=now,action='active' if active else 'cleared',actor='collector'))

async def collect(env):
    result={}
    voice=await env.monitor()
    for node in env.SETTINGS.get('agents',{}):
        payload={'time':env.stamp()}
        if node==env.SETTINGS.get('voice_node','silo1'):payload['voice']=voice
        try:payload['host']=await agent(env,node,'/metrics')
        except Exception as error:payload['agent_error']=str(error)
        store(env,node,payload);result[node]=payload
    return result

def routes(app,authorized,env):
    @app.get('/api/v1/monitor/nodes',dependencies=[Depends(authorized)])
    def latest():
        result={}
        with env.engine.connect() as c:
            for node in env.SETTINGS.get('agents',{}):
                r=c.execute(select(env.monitor_samples).where(env.monitor_samples.c.node_id==node).order_by(env.monitor_samples.c.sampled_at.desc()).limit(1)).mappings().first()
                result[node]={'sampled_at':r['sampled_at'],'stale':int(time.time())-r['sampled_at']>90,**r['payload']} if r else {'stale':True}
        return result
    @app.post('/api/v1/monitor/collect',dependencies=[Depends(authorized)])
    async def refresh():return await collect(env)
    @app.get('/api/v1/monitor/history/{node}',dependencies=[Depends(authorized)])
    def history(node:str,hours:int=24):
        if not 1<=hours<=168:raise HTTPException(422,'History supports 1–168 hours')
        with env.engine.connect() as c:return [dict(r) for r in c.execute(select(env.monitor_samples).where(env.monitor_samples.c.node_id==node,env.monitor_samples.c.sampled_at>int(time.time())-hours*3600).order_by(env.monitor_samples.c.sampled_at).limit(25000)).mappings()]
    @app.get('/api/v1/alarms',dependencies=[Depends(authorized)])
    def alarms():
        with env.engine.connect() as c:return [dict(r) for r in c.execute(select(env.alarms).order_by(env.alarms.c.last_seen.desc())).mappings()]
    @app.post('/api/v1/alarms/{identity}/ack',dependencies=[Depends(authorized)])
    def acknowledge(identity:str):
        from security import actor
        with env.engine.begin() as c:
            if not c.execute(update(env.alarms).where(env.alarms.c.id==identity).values(acknowledged=True)).rowcount:raise HTTPException(404,'Alarm not found')
            c.execute(insert(env.alarm_events).values(id=str(uuid.uuid4()),alarm_id=identity,time=int(time.time()),action='acknowledged',actor=actor.get()))
            env.record(c,'acknowledge','alarms',identity,{})
        return {'ok':True}
    @app.get('/api/v1/alarms/history',dependencies=[Depends(authorized)])
    def alarm_history():
        with env.engine.connect() as c:return [dict(r) for r in c.execute(select(env.alarm_events).order_by(env.alarm_events.c.time.desc()).limit(500)).mappings()]
    @app.get('/api/v1/nodes/{node}/logs/{unit}',dependencies=[Depends(authorized)])
    async def logs(node:str,unit:str):return await agent(env,node,'/logs/'+unit)
    @app.post('/api/v1/nodes/{node}/service',dependencies=[Depends(authorized)])
    async def service(node:str,data:dict):
        result=await agent(env,node,'/service','POST',data)
        with env.engine.begin() as c:env.record(c,'service','nodes',node,{'unit':data.get('unit'),'action':data.get('action')})
        return result
    @app.post('/api/v1/nodes/{node}/mixers',dependencies=[Depends(authorized)])
    async def mixers(node:str,data:dict):
        result=await agent(env,node,'/mixers','POST',data)
        with env.engine.begin() as c:env.record(c,'resize_mixers','nodes',node,{'count':data.get('count')})
        return result
