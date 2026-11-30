"""Read-only import from OPENVOCS; inserts missing rows, never overwrites edits."""
import asyncio
import ssl
import uuid
import json
from pathlib import Path
from sqlalchemy import select, insert
from websockets.asyncio.client import connect
from app import SETTINGS, engine, tables, initialize, rpc

def add(c, collection, identity, **fields):
    t=tables[collection]
    if not c.execute(select(t.c.id).where(t.c.id==identity)).first():
        c.execute(insert(t).values(id=identity,version=1,**fields))

def pair(*parts): return str(uuid.uuid5(uuid.NAMESPACE_URL,'/'.join(parts)))

async def main():
    initialize();cfg=SETTINGS['openvocs'];tls=ssl.create_default_context()
    if cfg.get('allow_self_signed'): tls.check_hostname=False;tls.verify_mode=ssl.CERT_NONE
    transport={'host':cfg['connect_host'],'port':cfg['connect_port']} if cfg.get('connect_host') else {}
    async with connect(cfg['url'],ssl=tls,proxy=None,open_timeout=8,**transport) as ws:
        client=str(uuid.uuid4());await rpc(ws,'login',{'user':cfg['user'],'password':cfg['password']},client)
        domains=(await rpc(ws,'admin_domains',client=client)).get('domains',[])
        with engine.begin() as c:
            add(c,'nodes','silo1',name='SILO1',address='silo1.dev.esoc.esa.int',websocket_url=cfg['url'])
            for domain_id in domains:
                d=(await rpc(ws,'get',{'type':'domain','id':domain_id},client)).get('result',{})
                add(c,'domains',domain_id,name=d.get('name',domain_id))
                for uid,u in d.get('users',{}).items():add(c,'users',uid,name=u.get('name',uid),domain_id=domain_id)
                for rid,r in d.get('roles',{}).items():
                    add(c,'roles',rid,name=r.get('name',rid),domain_id=domain_id)
                    for uid in r.get('users',{}):
                        if uid in d.get('users',{}):add(c,'user_roles',pair(uid,rid),user_id=uid,role_id=rid)
                for lid,l in d.get('loops',{}).items():
                    mc=l.get('multicast',{});add(c,'loops',lid,name=l.get('name',lid),domain_id=domain_id,multicast_ip=mc.get('host'),multicast_port=mc.get('port'))
                    for rid,rights in l.get('roles',{}).items():
                        if rid not in d.get('roles',{}):continue
                        sip=l.get('sip',{}).get('roles',{});sip_allowed=rid in sip
                        add(c,'permissions',pair(rid,lid),role_id=rid,loop_id=lid,listen=True,talk=bool(rights),sip_call=sip.get(rid) is True,sip_answer=sip_allowed,sip_end=sip_allowed)
                for pid,p in d.get('projects',{}).items():
                    add(c,'projects',pid,name=p.get('name',pid),domain_id=domain_id)
                print('Imported domain:',domain_id,'users:',len(d.get('users',{})),'loops:',len(d.get('loops',{})))
    sip_path=Path(__file__).parent/'.sip-import.json'
    if sip_path.exists():
        cfg=json.loads(sip_path.read_text())
        with engine.begin() as c:
            fields={k:cfg.get(k) for k in ('backend_host','backend_port','sip_host','sip_port','media_host','media_source_host','multicast_interface')}
            add(c,'sip_gateways','silo1-sip',name='SILO1 SIP',node_id='silo1',**fields)
            for line in cfg.get('lines',[]):
                fields={k:line.get(k,'no' if k=='rtcp_mux' else None) for k in ('name','loop_id','mode','enabled','extension','target_uri','media_port','rtp_port','rtcp_mux','dial_timeout_seconds','answer_timeout_seconds','retry_delay_seconds')}
                add(c,'sip_lines',line['id'],gateway_id='silo1-sip',**fields)
        print('Imported SIP gateway and',len(cfg.get('lines',[])),'lines')
    print('Read-only import complete. Password hashes and user state were not imported.')

if __name__=='__main__':asyncio.run(main())
