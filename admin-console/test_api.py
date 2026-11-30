import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, func
from sqlalchemy.pool import StaticPool
import app

@pytest.fixture
def client(monkeypatch):
    db=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    @event.listens_for(db,'connect')
    def fk(c,_):c.execute('PRAGMA foreign_keys=ON')
    monkeypatch.setattr(app,'engine',db)
    from db_migrations import upgrade
    upgrade(db, app.metadata, backup_dir=False)
    app.initialize()
    with TestClient(app.app) as c:yield c
    db.dispose()

def headers():return {'X-Admin-Token':app.SETTINGS['admin_token']}

def test_auth(client):
    assert client.get('/api/v1/entities/users').status_code==401

def test_database_schema_status(client):
    assert client.get('/api/v1/database/schema').status_code==401
    info=client.get('/api/v1/database/schema',headers=headers()).json()
    assert info['ready'] and info['current']==[info['head']]
    assert [item['revision'] for item in info['history']]==['0001_initial','0002_user_project','0003_sip_ptime','0004_sip_rtcp_mux']

def test_crud_concurrency_and_audit(client):
    h=headers();p='/api/v1/entities/domains'
    assert client.post(p,headers=h,json={'id':'demo','name':'Demo'}).status_code==201
    assert client.put(p+'/demo',headers=h,json={'name':'Changed','version':1}).status_code==200
    assert client.put(p+'/demo',headers=h,json={'name':'Stale','version':1}).status_code==409
    assert client.get(p,headers=h).json()[0]['name']=='Changed'
    assert len(client.get('/api/v1/audit',headers=h).json())==2
    assert client.delete(p+'/demo?version=1',headers=h).status_code==409
    assert client.delete(p+'/demo?version=2',headers=h).status_code==200

def test_references_and_rollback(client):
    h=headers()
    assert client.post('/api/v1/entities/projects',headers=h,json={'id':'p','domain_id':'missing'}).status_code==409
    assert client.get('/api/v1/audit',headers=h).json()==[]
    client.post('/api/v1/entities/domains',headers=h,json={'id':'d'})
    client.post('/api/v1/entities/projects',headers=h,json={'id':'p','domain_id':'d'})
    assert client.delete('/api/v1/entities/domains/d?version=1',headers=h).status_code==409

def test_validation_and_snapshot(client):
    h=headers()
    for data in [{'multicast_ip':'10.0.0.1'},{'multicast_port':70000},{'unknown':'x'}]:
        assert client.post('/api/v1/entities/loops',headers=h,json=data).status_code==422
    assert client.post('/api/v1/entities/sip_lines',headers=h,json={'mode':'outgoing_manual','enabled':True}).status_code==422
    r=client.post('/api/v1/revisions',headers=h).json()
    assert r['deployed'] is False and 'users' in r['configuration']

def native_fixture():
    return {'db/auth/localhost/config.json':{'id':'localhost','name':'Demo',
       'users':{'u':{'id':'u','password':{'hash':'DO_NOT_EXPOSE','salt':'salt'}}},
       'roles':{'r':{'id':'r','users':{'u':False},'layout':{'l':[{'page':1,'row':2,'column':1}]}}},
       'loops':{'l':{'id':'l','multicast':{'host':'239.2.0.1','port':3000,'extra':'preserve'},'roles':{'r':False}}},
       'layout':{'desktop':{'grid_rows':5,'grid_columns':6,'unknown':42}},'future_key':{'x':False}},
       'db/auth/localhost/project/config.json':{'id':'project','domain':'localhost','users':{},'roles':{},'loops':{}}}

def test_native_roundtrip_and_export_auth(client):
    import io,json,zipfile
    from native import import_documents,export_documents
    docs=native_fixture()
    with app.engine.begin() as c:import_documents(c,docs)
    with app.engine.connect() as c:
        actual,report=export_documents(c)
        assert actual==docs and report['valid'] and all(not x['changed'] for x in report['files'])
    report=client.get('/api/v1/native/preview',headers=headers()).json()
    assert 'DO_NOT_EXPOSE' not in str(report)
    assert client.post('/api/v1/native/export').status_code==401
    response=client.post('/api/v1/native/export',headers=headers());assert response.status_code==200
    with zipfile.ZipFile(io.BytesIO(response.content)) as z:
        assert {name:json.loads(z.read(name)) for name in z.namelist()}==docs

def test_native_overlay_and_reconciliation_guard(client):
    from native import import_documents,export_documents
    docs=native_fixture()
    with app.engine.begin() as c:import_documents(c,docs)
    assert client.put('/api/v1/entities/loops/l',headers=headers(),json={'name':'Renamed','version':1}).status_code==200
    with app.engine.connect() as c:
        actual,report=export_documents(c)
        expected=native_fixture();expected['db/auth/localhost/config.json']['loops']['l']['name']='Renamed'
        assert actual==expected and report['valid']
    changed=native_fixture();changed['db/auth/localhost/config.json']['name']='External change'
    with pytest.raises(ValueError):
        with app.engine.begin() as c:import_documents(c,changed)
    client.post('/api/v1/entities/users',headers=headers(),json={'id':'new','domain_id':'localhost'})
    assert client.post('/api/v1/native/export',headers=headers()).status_code==409

def test_sip_conflicts_and_partial_updates(client):
    h=headers()
    def add(name,data):return client.post('/api/v1/entities/'+name,headers=h,json=data)
    add('nodes',{'id':'node'})
    add('loops',{'id':'l1'});add('loops',{'id':'l2'})
    assert add('sip_gateways',{'id':'bad','node_id':'node','media_source_host':'0.0.0.0'}).status_code==422
    assert add('sip_gateways',{'id':'gw','node_id':'node','sip_host':'192.0.2.10','sip_port':5060}).status_code==201
    first={'id':'line1','gateway_id':'gw','loop_id':'l1','mode':'incoming_manual','extension':'801103','enabled':True,'media_port':51000,'rtp_port':52000}
    assert add('sip_lines',first).status_code==201
    second={**first,'id':'line2','loop_id':'l2','media_port':51002,'rtp_port':52064}
    assert add('sip_lines',second).status_code==409
    second['extension']='801104';second['rtp_port']=52000
    assert add('sip_lines',second).status_code==409
    second['rtp_port']=52002;second['media_port']=52001
    assert add('sip_lines',second).status_code==409
    second['media_port']=51002
    assert add('sip_lines',second).status_code==201
    p='/api/v1/entities/sip_lines/line2'
    assert client.put(p,headers=h,json={'version':1,'retry_delay_seconds':0}).status_code==422
    assert client.put(p,headers=h,json={'version':1,'media_port':51000}).status_code==409
    result=client.put(p,headers=h,json={'version':1,'answer_timeout_seconds':90})
    assert result.status_code==200 and result.json()['version']==2

def test_fixed_rtp_pair_boundaries_and_collisions(client):
    h=headers()
    def add(kind,data):return client.post('/api/v1/entities/'+kind,headers=h,json=data)
    add('nodes',{'id':'n'})
    add('sip_gateways',{'id':'g','node_id':'n','sip_host':'192.0.2.1','sip_port':5061})
    for identity in ('a','b','c'):add('loops',{'id':identity})
    line={'id':'a','gateway_id':'g','loop_id':'a','mode':'incoming_auto','extension':'801100','enabled':True,'media_port':51000,'rtp_port':65534}
    assert add('sip_lines',line).status_code==201
    line.update(id='b',loop_id='b',extension='801101',media_port=51002,rtp_port=5060)
    assert add('sip_lines',line).status_code==422  # RTCP would use SIP's 5061.
    line['rtp_port']=65533
    assert add('sip_lines',line).status_code==422
    line['rtp_port']=65532
    assert add('sip_lines',line).status_code==201  # Adjacent pair, no 32-port reservation.
    line.update(id='c',loop_id='c',extension='801102',media_port=65535,rtp_port=52000)
    assert add('sip_lines',line).status_code==409  # Mixer socket collides with line a's RTCP.

def test_assignments_and_layout_positions(client):
    h=headers()
    def add(name,data):return client.post('/api/v1/entities/'+name,headers=h,json=data)
    add('users',{'id':'u'});add('roles',{'id':'r'})
    assert add('user_roles',{'user_id':'u','role_id':'r'}).status_code==201
    assert add('user_roles',{'user_id':'u','role_id':'r'}).status_code==409
    add('loops',{'id':'l1'});add('loops',{'id':'l2'})
    add('layouts',{'id':'layout','rows':2,'columns':2})
    row={'layout_id':'layout','loop_id':'l1','page':1,'row':3,'column':1}
    assert add('layout_items',row).status_code==422
    row['row']=1
    assert add('layout_items',row).status_code==201
    row['loop_id']='l2'
    assert add('layout_items',row).status_code==409

def test_multicast_suggestions_and_conflicts(client):
    h=headers();url='/api/v1/entities/loops'
    client.post(url,headers=h,json={'id':'one','multicast_ip':'239.2.0.1'})
    client.post(url,headers=h,json={'id':'outside','multicast_ip':'239.2.0.123'})
    available=client.get('/api/v1/multicast/available',headers=h).json()
    assert available['suggested']=='239.2.0.2' and len(available['addresses'])==99
    assert '239.2.0.1' not in available['addresses'] and '239.2.0.123' not in available['addresses']
    assert client.post(url,headers=h,json={'id':'duplicate','multicast_ip':'239.2.0.1'}).status_code==409
    assert client.put(url+'/one',headers=h,json={'version':1,'name':'Renamed'}).status_code==200
    assert client.get('/api/v1/multicast/available').status_code==401
    from sqlalchemy import insert
    with app.engine.begin() as c:
        for i in range(2,101):c.execute(insert(app.tables['loops']).values(id=str(i),version=1,multicast_ip=f'239.2.0.{i}'))
    available=client.get('/api/v1/multicast/available',headers=h).json()
    assert available['addresses']==[] and available['suggested'] is None

def test_native_creation_password_and_relationships(client):
    import base64,hashlib
    from native import import_documents,export_documents
    with app.engine.begin() as c:import_documents(c,native_fixture())
    h=headers()
    def add(name,data):
        r=client.post('/api/v1/entities/'+name,headers=h,json=data);assert r.status_code==201,r.text;return r.json()
    add('users',{'id':'new','domain_id':'localhost','name':'New user'})
    assert client.post('/api/v1/native/export',headers=h).status_code==409
    assert client.post('/api/v1/users/new/password',json={'password':'Test-password-123'}).status_code==401
    assert client.post('/api/v1/users/new/password',headers=h,json={'password':'Test-password-123'}).status_code==200
    add('roles',{'id':'new-role','domain_id':'localhost','name':'New role'})
    add('loops',{'id':'new-loop','domain_id':'localhost','name':'New loop','multicast_ip':'239.2.0.2','multicast_port':3000})
    add('user_roles',{'user_id':'new','role_id':'new-role'})
    add('permissions',{'role_id':'new-role','loop_id':'new-loop','listen':True,'talk':True,'sip_call':False,'sip_answer':False,'sip_end':False})
    with app.engine.connect() as c:docs,report=export_documents(c)
    assert report['valid'],report['issues']
    d=docs['db/auth/localhost/config.json'];pw=d['users']['new']['password']
    assert 0<pw['workfactor']<=65535 and b'\x00' not in base64.b64decode(pw['salt'])
    assert hashlib.pbkdf2_hmac('sha3_512',b'Test-password-123',base64.b64decode(pw['salt']),pw['workfactor'],64)==base64.b64decode(pw['hash'])
    assert d['roles']['new-role']['users']=={'new':False}
    assert d['loops']['new-loop']['roles']=={'new-role':True}
    assert 'Test-password-123' not in str(d)
    audit=client.get('/api/v1/audit',headers=h).text
    assert pw['hash'] not in audit and pw['salt'] not in audit and 'Test-password-123' not in audit

def test_native_deletion_cleans_raw_layout_and_permissions(client):
    from native import import_documents,export_documents
    with app.engine.begin() as c:import_documents(c,native_fixture())
    h=headers()
    for name in ('permissions','user_roles','role_layouts'):
        for r in client.get('/api/v1/entities/'+name,headers=h).json():
            assert client.delete('/api/v1/entities/'+name+'/'+r['id'],params={'version':r['version']},headers=h).status_code==200
    for name,identity in [('loops','l'),('roles','r'),('users','u')]:
        assert client.delete('/api/v1/entities/'+name+'/'+identity,params={'version':1},headers=h).status_code==200
    with app.engine.connect() as c:docs,report=export_documents(c)
    assert report['valid'],report['issues']
    d=docs['db/auth/localhost/config.json']
    assert d['loops']=={} and d['roles']=={} and d['users']=={}
    assert d['future_key']=={'x':False}


def test_sip_rtcp_mux_and_explicit_ports(client):
    h=headers()
    def add(kind,data):return client.post('/api/v1/entities/'+kind,headers=h,json=data)
    add('nodes',{'id':'node'})
    add('sip_gateways',{'id':'gateway','node_id':'node','sip_host':'192.0.2.1','sip_port':5060})
    add('loops',{'id':'loop'})
    line={'id':'line','gateway_id':'gateway','loop_id':'loop','mode':'incoming_auto','extension':'801100','enabled':True}
    assert add('sip_lines',line).status_code==422
    line['rtp_port']=8000
    saved=add('sip_lines',line)
    assert saved.status_code==201
    assert client.get('/api/v1/entities/sip_lines',headers=h).json()[0]['rtcp_mux']=='no'
    path='/api/v1/entities/sip_lines/line'
    for invalid in ('detect','YES',True,1):
        assert client.put(path,headers=h,json={'version':1,'rtcp_mux':invalid}).status_code==422
    assert client.put(path,headers=h,json={'version':1,'rtp_port':None}).status_code==422
    for version,mode in enumerate(('yes','auto','no'),1):
        result=client.put(path,headers=h,json={'version':version,'rtcp_mux':mode})
        assert result.status_code==200
    # The PJSIP fallback socket is still reserved even with mux enabled.
    add('loops',{'id':'other'})
    other={**line,'id':'other','loop_id':'other','extension':'801101','rtp_port':8002,'media_port':8001,'rtcp_mux':'yes'}
    assert add('sip_lines',other).status_code==409
