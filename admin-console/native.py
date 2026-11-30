"""Lossless native JSON baseline and explicit field overlays. No deployment."""
import copy
import hashlib
import json
import uuid
import zipfile
from sqlalchemy import select, insert
from app import tables, sources, stamp

def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def key(*parts):return str(uuid.uuid5(uuid.NAMESPACE_URL,'native/'+'/'.join(map(str,parts))))

def assign(doc,path,value):
    for part in path[:-1]:
        if isinstance(doc,dict):doc=doc.setdefault(part,{})
        else:doc=doc[part]
    if value is None:
        if isinstance(doc,dict):doc.pop(path[-1],None)
        else:raise ValueError('Cannot delete an indexed value')
    else:doc[path[-1]]=copy.deepcopy(value)

def import_documents(conn,documents,populate=True):
    pending={}
    def row(collection,identity,docpath,pointer,mapping,**values):
        t=tables[collection]
        if collection in ('user_roles','permissions','role_layouts','domain_layouts'):
            keys={'user_roles':('user_id','role_id'),'permissions':('role_id','loop_id'),'role_layouts':('role_id',),'domain_layouts':('domain_id','name')}[collection]
            match=conn.execute(select(t.c.id).where(*(t.c[k]==values[k] for k in keys))).first()
            if match:identity=match[0]
        existing=conn.execute(select(t).where(t.c.id==identity)).mappings().first()
        if not existing and populate:conn.execute(insert(t).values(id=identity,version=1,**values))
        # Baseline is the imported value, never the potentially edited current row.
        pending[docpath].append({'collection':collection,'id':identity,'pointer':pointer,
                                 'mapping':mapping,'baseline':values})
    for path in documents:
        if '..' in path.split('/') or path.startswith('/') or path.endswith('state.json'):
            raise ValueError('Unsupported source path')
        pending[path]=[]
        old=conn.execute(select(sources).where(sources.c.id==path)).mappings().first()
        if old:
            if old['digest']!=digest(documents[path]):raise ValueError('Source changed; explicit reconciliation is required: '+path)
            pending[path]=None
    auth=[(p,d) for p,d in documents.items() if p.startswith('db/auth/') and p.endswith('/config.json') and pending[p] is not None]
    for path,doc in auth:
        identity=doc['id'];domain=doc.get('domain')
        if not domain:row('domains',identity,path,[],{'name':['name']},name=doc.get('name',identity))
    for path,doc in auth:
        identity=doc['id'];domain=doc.get('domain');owner=domain or identity;project=identity if domain else None
        if domain:row('projects',identity,path,[],{'name':['name']},name=doc.get('name',identity),domain_id=domain)
        for collection in ('users','roles','loops'):
            for identity,obj in doc.get(collection,{}).items():
                vals={'name':obj.get('name',identity),'domain_id':owner}
                mapping={'name':['name']}
                vals['project_id']=project
                if collection=='loops':
                    vals.update(multicast_ip=obj.get('multicast',{}).get('host'),multicast_port=obj.get('multicast',{}).get('port'))
                    mapping.update(multicast_ip=['multicast','host'],multicast_port=['multicast','port'])
                row(collection,identity,path,[collection,identity],mapping,**vals)
        for rid,role in doc.get('roles',{}).items():
            if 'layout' in role:
                row('role_layouts',key(path,rid),path,['roles',rid],{'positions':['layout']},name=role.get('name',rid),role_id=rid,positions=role['layout'])
            for uid,value in role.get('users',{}).items():
                t=tables['users']
                if conn.execute(select(t.c.id).where(t.c.id==uid)).first():
                    row('user_roles',key(path,uid,rid),path,['roles',rid,'users'],{},user_id=uid,role_id=rid)
        for layout,settings in doc.get('layout',{}).items():
            row('domain_layouts',key(path,layout),path,['layout',layout],{'settings':[]},name=layout,domain_id=owner,settings=settings)
        for lid,loop in doc.get('loops',{}).items():
            for rid,rights in loop.get('roles',{}).items():
                if not conn.execute(select(tables['roles'].c.id).where(tables['roles'].c.id==rid)).first():continue
                sip=loop.get('sip',{}).get('roles',{})
                row('permissions',key(path,rid,lid),path,['loops',lid],{'talk':['roles',rid]},
                    role_id=rid,loop_id=lid,listen=True,talk=bool(rights),sip_call=sip.get(rid) is True,sip_answer=rid in sip,sip_end=rid in sip)
    # Service JSONs remain complete, including unknown version-specific keys.
    node=tables['nodes']
    if populate and not conn.execute(select(node.c.id).where(node.c.id=='silo1')).first():
        conn.execute(insert(node).values(id='silo1',version=1,name='SILO1',address='silo1.dev.esoc.esa.int'))
    for path,doc in documents.items():
        if pending[path] is None or path.startswith('db/'):continue
        if path=='sip.json' or path.endswith('/sip.json'):
            gid=path.split('/')[-2] if path.startswith('nodes/') else 'silo1-sip'
            nid=path.split('/')[1] if path.startswith('nodes/') else 'silo1'
            fields=('backend_host','backend_port','sip_host','sip_port','ptime_ms','media_host','media_source_host','multicast_interface')
            row('sip_gateways',gid,path,[],{k:[k] for k in fields},name=gid,node_id=nid,**{k:doc.get(k,20 if k=='ptime_ms' else None) for k in fields})
            for i,line in enumerate(doc.get('lines',[])):
                fields=('name','loop_id','mode','enabled','extension','target_uri','media_port','rtp_port','rtcp_mux','dial_timeout_seconds','answer_timeout_seconds','retry_delay_seconds')
                row('sip_lines',line['id'],path,['lines',i],{k:[k] for k in fields},gateway_id=gid,**{k:line.get(k,'no' if k=='rtcp_mux' else None) for k in fields})
        else:
            row('services','silo1-'+path[:-5],path,[],{'settings':[]},node_id='silo1',name=path[:-5],kind=path[:-5],enabled=True,desired_instances=None,settings=doc)
    for path,bindings in pending.items():
        if bindings is not None:
            conn.execute(insert(sources).values(id=path,path=path,imported_at=stamp(),digest=digest(documents[path]),document=documents[path],bindings=bindings))

def export_documents(conn):
    from auth_export import HANDLED,overlay
    from config_export import HANDLED as STRUCTURAL,structure,sip
    documents={};report=[];issues=[];bound=set()
    all_bindings={}
    originals={r['path']:r['document'] for r in conn.execute(select(sources)).mappings()}
    for source in conn.execute(select(sources)).mappings():
        doc=copy.deepcopy(source['document']);path=source['path']
        all_bindings[path]=source['bindings']
        for b in source['bindings']:
            bound.add((b['collection'],b['id']))
            if b['collection'] in HANDLED|STRUCTURAL:continue
            t=tables[b['collection']];current=conn.execute(select(t).where(t.c.id==b['id'])).mappings().first()
            if not current:
                issues.append(f"Deletion needs reference-aware export: {b['collection']}/{b['id']}");continue
            for field,old in b['baseline'].items():
                value=current[field]
                if value==old:continue
                if field not in b['mapping']:
                    issues.append(f"Unmapped structural change: {b['collection']}/{b['id']}/{field}");continue
                target=b['pointer']+b['mapping'][field]
                if not target:doc=copy.deepcopy(value)
                else:assign(doc,target,value)
        documents[path]=doc
        report.append({'path':path,'original_digest':source['digest']})
    issues.extend(structure(conn,documents,all_bindings,originals))
    issues.extend(overlay(conn,documents,all_bindings,originals))
    issues.extend(sip(conn,documents,all_bindings,originals))
    report=[{'path':path,'changed':documents.get(path)!=originals.get(path),
             'removed':path not in documents,'added':path not in originals,
             'original_digest':digest(originals[path]) if path in originals else None,
             'export_digest':digest(documents[path]) if path in documents else None}
            for path in sorted(set(documents)|set(originals))]
    # Never imply a complete export if newly created or unsupported entities exist.
    for collection in ('domains','projects','users','roles','loops','permissions','user_roles','role_layouts','domain_layouts','services','sip_gateways','sip_lines'):
        if collection in HANDLED|STRUCTURAL:continue
        for row in conn.execute(select(tables[collection].c.id)).mappings():
            if (collection,row['id']) not in bound:issues.append(f'Unmapped new record: {collection}/{row["id"]}')
    return documents,{'files':report,'issues':issues,'valid':bool(report) and not issues,'deployed':False}

def read_bundle(path):
    with zipfile.ZipFile(path) as z:
        return {name:json.loads(z.read(name)) for name in z.namelist()}
