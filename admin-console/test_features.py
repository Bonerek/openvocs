import json,copy,time
import pytest
from sqlalchemy import select,insert,update
from test_api import client,headers,native_fixture
import app

def test_individual_login_permissions_and_logout(client):
    h=headers();password='Administrator-password-123'
    for username,role in [('administrator','admin'),('reader','viewer'),('operator','operator')]:
        assert client.post('/api/v1/admin/accounts',headers=h,json={'username':username,'role':role,'password':password}).status_code==201
    assert client.post('/api/v1/auth/login',json={'username':'reader','password':'wrong'}).status_code==401
    login=client.post('/api/v1/auth/login',json={'username':'reader','password':password}).json();viewer={'X-Admin-Token':login['token']}
    assert client.get('/api/v1/auth/me',headers=viewer).json()['username']=='reader'
    assert client.get('/api/v1/entities/loops',headers=viewer).status_code==200
    assert client.post('/api/v1/entities/domains',headers=viewer,json={'id':'forbidden'}).status_code==403
    assert client.post('/api/v1/native/export',headers=viewer).status_code==403
    admin=client.post('/api/v1/auth/login',json={'username':'administrator','password':password}).json();admin_h={'X-Admin-Token':admin['token']}
    assert client.post('/api/v1/entities/domains',headers=admin_h,json={'id':'owned'}).status_code==201
    audit=client.get('/api/v1/audit',headers=admin_h).json()
    assert any(e['action']=='create' and e['entity']=='domains' and e['details']['actor']=='administrator' for e in audit)
    account_id=admin['account']['id']
    assert client.put('/api/v1/admin/accounts/'+account_id,headers=h,json={'disabled':True}).status_code==409
    assert client.post('/api/v1/auth/logout',headers=viewer).status_code==200
    assert client.get('/api/v1/auth/me',headers=viewer).status_code==401

def test_structural_scope_and_sip_export(client):
    from native import import_documents,export_documents
    docs=native_fixture();docs['sip.json']={'backend_host':'127.0.0.1','sip_host':'192.0.2.1','sip_port':5060,'media_host':'127.0.0.1','multicast_interface':'192.0.2.1','future':False,'lines':[{'id':'first','loop_id':'l','mode':'incoming_auto','extension':'801103','media_port':51000,'rtp_port':52000,'enabled':True,'extra':'keep'}]}
    with app.engine.begin() as c:import_documents(c,docs)
    h=headers()
    assert client.put('/api/v1/entities/loops/l',headers=h,json={'version':1,'project_id':'project'}).status_code==200
    assert client.post('/api/v1/entities/loops',headers=h,json={'id':'l2','domain_id':'localhost','multicast_ip':'239.2.0.2','multicast_port':3000}).status_code==201
    assert client.post('/api/v1/entities/sip_lines',headers=h,json={'id':'second','gateway_id':'silo1-sip','loop_id':'l2','mode':'incoming_manual','extension':'801104','media_port':51002,'rtp_port':52064,'enabled':True}).status_code==201
    with app.engine.connect() as c:exported,report=export_documents(c)
    assert report['valid'],report['issues']
    assert 'l' not in exported['db/auth/localhost/config.json']['loops']
    assert exported['db/auth/localhost/project/config.json']['loops']['l']['multicast']['extra']=='preserve'
    assert exported['sip.json']['lines'][0]['extra']=='keep' and len(exported['sip.json']['lines'])==2
    assert client.delete('/api/v1/entities/sip_lines/first?version=1',headers=h).status_code==200
    with app.engine.connect() as c:exported,report=export_documents(c)
    assert report['valid'] and len(exported['sip.json']['lines'])==1

def test_profile_layout_editor_and_access_manifest(client):
    h=headers()
    def add(name,data):
        r=client.post('/api/v1/entities/'+name,headers=h,json=data);assert r.status_code==201,r.text
    add('profiles',{'id':'p','name':'Mission'})
    add('users',{'id':'u'});add('roles',{'id':'r'})
    add('user_profiles',{'user_id':'u','profile_id':'p'});add('role_profiles',{'role_id':'r','profile_id':'p'})
    add('loops',{'id':'l'});add('profile_loops',{'profile_id':'p','loop_id':'l'})
    add('layouts',{'id':'layout','profile_id':'p','rows':2,'columns':2})
    payload={'version':1,'items':[{'loop_id':'l','page':1,'row':1,'column':2}]}
    assert client.put('/api/v1/layout-editor/layout',headers=h,json=payload).status_code==200
    assert client.put('/api/v1/layout-editor/layout',headers=h,json=payload).status_code==409
    manifest=client.get('/api/v1/profiles/manifest',headers=h).json()['profiles'][0]
    assert manifest['users']==['u'] and manifest['roles']==['r'] and manifest['layouts'][0]['positions'][0]['column']==2
    assert 'password' not in str(manifest)

def test_monitor_history_and_alarm_transitions(client):
    import monitoring
    h=headers();client.post('/api/v1/entities/nodes',headers=h,json={'id':'node'})
    client.post('/api/v1/entities/alarm_rules',headers=h,json={'id':'cpu','node_id':'node','name':'CPU','metric':'cpu_percent','comparison':'gt','threshold':80,'enabled':True})
    monitoring.store(app,'node',{'host':{'cpu_percent':90}})
    alarms=client.get('/api/v1/alarms',headers=h).json();assert alarms[0]['active'] and not alarms[0]['acknowledged']
    assert client.post('/api/v1/alarms/cpu/ack',headers=h).status_code==200
    monitoring.store(app,'node',{'host':{'cpu_percent':40}})
    alarms=client.get('/api/v1/alarms',headers=h).json();assert not alarms[0]['active']
    assert len(client.get('/api/v1/monitor/history/node',headers=h).json())==2
    assert len(client.get('/api/v1/alarms/history',headers=h).json())==3

def test_agent_path_drift_and_rollback(tmp_path,monkeypatch):
    import agent
    root=tmp_path/'runtime';root.mkdir();web=tmp_path/'web';web.mkdir();jobs=tmp_path/'jobs';jobs.mkdir()
    monkeypatch.setattr(agent.os,'chown',lambda *a:None,raising=False)
    monkeypatch.setattr(agent,'CONFIG',{'runtime':str(root),'webroot':str(web),'storage':str(jobs)})
    (root/'vocs.json').write_text(json.dumps({'value':1}))
    with pytest.raises(ValueError):agent.target('../state.json')
    with pytest.raises(ValueError):agent.target('db/state.json')
    with pytest.raises(ValueError):agent.stage({'files':{'vocs.json':{'expected':'wrong','content':{'value':2}}}})
    job=agent.stage({'files':{'vocs.json':{'expected':agent.sha({'value':1}),'content':{'value':2}}},'restarts':[]})
    assert agent.apply(job['id'])['state']=='applied'
    assert json.loads((root/'vocs.json').read_text())=={'value':2}
    assert agent.rollback(job['id'])['state']=='rolled_back'
    assert json.loads((root/'vocs.json').read_text())=={'value':1}

def test_deployment_apply_rebase_and_rollback_preserve_drafts(client,monkeypatch):
    import deployment
    from native import import_documents,export_documents
    with app.engine.begin() as c:import_documents(c,native_fixture())
    h=headers();client.put('/api/v1/entities/loops/l',headers=h,json={'version':1,'name':'Planned name'})
    calls=[]
    async def fake_agent(env,node,path,method='GET',data=None):
        calls.append(path)
        if path=='/digests':return {}
        if path=='/stage':return {'id':'12345678-1234-4234-8234-123456789012'}
        if path=='/metrics':return {'services':[]}
        return {'state':'applied' if path=='/apply' else 'rolled_back'}
    async def fake_voice(env,event,parameter=None):
        if event!='get':return {}
        doc=copy.deepcopy(native_fixture()['db/auth/localhost/'+('project/' if parameter['type']=='project' else '')+'config.json'])
        if calls[-1]=='/apply' and parameter['type']=='domain':doc['loops']['l']['name']='Planned name'
        return {'result':doc}
    monkeypatch.setattr(deployment,'agent',fake_agent);monkeypatch.setattr(deployment,'voice',fake_voice)
    plan=client.post('/api/v1/deployments/plan',headers=h,json={'node_id':'silo1'});assert plan.status_code==200,plan.text
    plan=plan.json();client.put('/api/v1/entities/loops/l',headers=h,json={'version':2,'name':'Newer draft'})
    response=client.post('/api/v1/deployments/'+plan['id']+'/apply',headers=h,json={'digest':'wrong'})
    assert response.status_code==409
    response=client.post('/api/v1/deployments/'+plan['id']+'/apply',headers=h,json={'digest':plan['digest']});assert response.status_code==200,response.text
    assert client.get('/api/v1/entities/loops',headers=h).json()[0]['name']=='Newer draft'
    with app.engine.connect() as c:
        source=c.execute(select(app.sources).where(app.sources.c.id=='db/auth/localhost/config.json')).mappings().first()
        assert source['document']['loops']['l']['name']=='Planned name'
    response=client.post('/api/v1/deployments/'+plan['id']+'/rollback',headers=h,json={'digest':plan['digest']});assert response.status_code==200,response.text
    assert client.get('/api/v1/entities/loops',headers=h).json()[0]['name']=='Newer draft'
    with app.engine.connect() as c:
        source=c.execute(select(app.sources).where(app.sources.c.id=='db/auth/localhost/config.json')).mappings().first()
        assert 'name' not in source['document']['loops']['l']
    assert '/apply' in calls and '/rollback' in calls

def test_deployment_failure_restores_previous_files(client,monkeypatch):
    import deployment
    from native import import_documents
    with app.engine.begin() as c:import_documents(c,native_fixture())
    h=headers();client.put('/api/v1/entities/loops/l',headers=h,json={'version':1,'name':'Changed'})
    calls=[]
    async def fake_agent(env,node,path,method='GET',data=None):
        calls.append(path)
        if path=='/digests':return {}
        if path=='/stage':return {'id':'12345678-1234-4234-8234-123456789012'}
        if path=='/apply':raise RuntimeError('simulated failure')
        return {'state':'rolled_back'}
    async def fake_voice(*args,**kwargs):return {}
    monkeypatch.setattr(deployment,'agent',fake_agent);monkeypatch.setattr(deployment,'voice',fake_voice)
    plan=client.post('/api/v1/deployments/plan',headers=h,json={}).json()
    assert client.post('/api/v1/deployments/'+plan['id']+'/apply',headers=h,json={'digest':plan['digest']}).status_code==409
    status=client.get('/api/v1/deployments/'+plan['id'],headers=h).json()
    assert status['state']=='rolled_back' and '/rollback' in calls

def test_new_scopes_gateway_and_native_layout_export(client):
    from native import import_documents,export_documents
    with app.engine.begin() as c:import_documents(c,native_fixture())
    h=headers()
    def add(collection,data):
        response=client.post('/api/v1/entities/'+collection,headers=h,json=data)
        assert response.status_code==201,response.text
    add('domains',{'id':'new-domain','name':'New domain'})
    add('projects',{'id':'mission','name':'Mission','domain_id':'new-domain'})
    add('loops',{'id':'mission-loop','name':'SIP','domain_id':'new-domain','project_id':'mission','multicast_ip':'239.2.0.2','multicast_port':3000})
    add('roles',{'id':'mission-role','domain_id':'new-domain','project_id':'mission'})
    add('role_layouts',{'role_id':'mission-role','positions':{'mission-loop':[{'page':1,'row':1,'column':1}]}})
    add('nodes',{'id':'remote'})
    add('sip_gateways',{'id':'remote-gw','node_id':'remote','sip_host':'192.0.2.5','sip_port':5060})
    add('sip_lines',{'id':'incoming','gateway_id':'remote-gw','loop_id':'mission-loop','mode':'incoming_auto','extension':'801105','rtp_port':52000,'media_port':51000,'enabled':True})
    with app.engine.connect() as c:docs,report=export_documents(c)
    assert report['valid'],report['issues']
    project=docs['db/auth/new-domain/mission/config.json']
    assert project['domain']=='new-domain' and 'mission-loop' in project['loops']
    assert project['roles']['mission-role']['layout']['mission-loop'][0]['row']==1
    assert docs['nodes/remote/gateways/remote-gw/sip.json']['lines'][0]['extension']=='801105'

def test_auth_readback_rejects_wrong_runtime(client,monkeypatch):
    import asyncio,deployment
    async def wrong_runtime(*args,**kwargs):return {'result':{'users':{},'roles':{},'loops':{}}}
    monkeypatch.setattr(deployment,'voice',wrong_runtime)
    with pytest.raises(ValueError,match='Loaded users differ'):
        asyncio.run(deployment.verify_auth(app,native_fixture()))

def test_gateway_agent_service_rollback(tmp_path,monkeypatch):
    import agent
    root=tmp_path/'runtime';root.mkdir();web=tmp_path/'web';web.mkdir();jobs=tmp_path/'jobs';jobs.mkdir()
    monkeypatch.setattr(agent.os,'chown',lambda *a:None,raising=False)
    monkeypatch.setattr(agent,'CONFIG',{'runtime':str(root),'webroot':str(web),'storage':str(jobs)})
    calls=[]
    def command(args):
        calls.append(args)
        return 'inactive' if '--property=ActiveState' in args else ''
    monkeypatch.setattr(agent,'command',command)
    assert agent.unit_allowed('openvocs-sip@remote-gw')
    assert not agent.unit_allowed('openvocs-sip@../invalid')
    job=agent.stage({'files':{'gateways/remote-gw/sip.json':{'expected':None,'content':{'lines':[]}}},'restarts':['openvocs-sip@remote-gw']})
    agent.apply(job['id']);assert (root/'gateways/remote-gw/sip.json').exists()
    result=agent.rollback(job['id']);assert not (root/'gateways/remote-gw/sip.json').exists()
    assert result['service_states']=={'openvocs-sip@remote-gw':'inactive'}
    assert calls[-1]==['systemctl','stop','openvocs-sip@remote-gw']

def test_sip_packetization_validation_and_lossless_export(client):
    from native import import_documents,export_documents
    docs=native_fixture()
    docs['sip.json']={'sip_host':'192.0.2.1','sip_port':5060,'custom':'keep','lines':[{'id':'first','loop_id':'l','mode':'incoming_auto','extension':'801103','rtp_port':8000,'rtcp_mux':'no','enabled':True}]}
    with app.engine.begin() as connection:import_documents(connection,docs)
    with app.engine.connect() as connection:
        exported,report=export_documents(connection)
        assert report['valid'] and exported==docs
    gateway=client.get('/api/v1/entities/sip_gateways',headers=headers()).json()[0]
    assert gateway['ptime_ms']==20
    path='/api/v1/entities/sip_gateways/'+gateway['id']
    for invalid in (0,15,121,True,20.5,'30'):
        assert client.put(path,headers=headers(),json={'version':1,'ptime_ms':invalid}).status_code==422
    assert client.put(path,headers=headers(),json={'version':1,'ptime_ms':30}).status_code==200
    with app.engine.connect() as connection:exported,report=export_documents(connection)
    assert report['valid'] and exported['sip.json']['ptime_ms']==30 and exported['sip.json']['custom']=='keep'
    assert client.put(path,headers=headers(),json={'version':2,'ptime_ms':None}).status_code==200
    with app.engine.connect() as connection:exported,report=export_documents(connection)
    assert report['valid'] and 'ptime_ms' not in exported['sip.json']

def test_sip_monitor_authorizes_without_operating_calls(client,monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager
    calls=[]
    @asynccontextmanager
    async def connection(*args,**kwargs):yield object()
    async def rpc(ws,event,parameter=None,client=None):
        calls.append((event,parameter))
        if event=='list_sip_status':
            assert ('authorize',{'role':'monitor-role'}) in calls
            return {'status':{'ptime_ms':30,'registered':True}}
        return {}
    monkeypatch.setattr(app,'connect',connection);monkeypatch.setattr(app,'rpc',rpc)
    monkeypatch.setattr(app,'SETTINGS',{'openvocs':{'url':'wss://example.test/api','user':'reader','password':'private','control_role':'monitor-role','allow_self_signed':True}})
    result=asyncio.run(app.monitor())
    assert result['sip']['status']['ptime_ms']==30
    assert [e for e,p in calls]==['login','state_mixer','get_clients','authorize','list_sip_status']


def test_rtcp_mux_native_roundtrip_and_export(client):
    from native import import_documents,export_documents
    docs=native_fixture()
    docs['sip.json']={'sip_host':'192.0.2.1','sip_port':5060,'lines':[{'id':'first','loop_id':'l','mode':'incoming_auto','extension':'801100','rtp_port':8000,'rtcp_mux':'auto','enabled':True,'vendor':'keep'}]}
    with app.engine.begin() as connection:import_documents(connection,docs)
    with app.engine.connect() as connection:
        exported,report=export_documents(connection)
        assert report['valid'] and exported==docs
    result=client.put('/api/v1/entities/sip_lines/first',headers=headers(),json={'version':1,'rtcp_mux':'yes'})
    assert result.status_code==200
    with app.engine.connect() as connection:exported,report=export_documents(connection)
    assert report['valid'] and exported['sip.json']['lines'][0]['rtcp_mux']=='yes'
    assert exported['sip.json']['lines'][0]['rtp_port']==8000 and exported['sip.json']['lines'][0]['vendor']=='keep'
