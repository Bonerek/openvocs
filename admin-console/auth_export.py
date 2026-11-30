"""Reference-aware native auth export, preserving unmodelled source fields."""
import copy
from sqlalchemy import select
from app import tables,credentials
from native import assign

HANDLED={'users','roles','loops','permissions','user_roles','role_layouts','domain_layouts'}

def overlay(conn,documents,bindings,baseline_documents=None):
    issues=[]
    records={name:{r['id']:dict(r) for r in conn.execute(select(tables[name])).mappings()} for name in HANDLED}
    baseline_documents=baseline_documents or {}
    originals={(b['collection'],b['id']):(path,b) for path,items in bindings.items() for b in items if b['collection'] in HANDLED}
    auth={path:doc for path,doc in documents.items() if path.startswith('db/auth/')}
    passwords={r['user_id']:r['password'] for r in conn.execute(select(credentials)).mappings()}
    def locate(collection,identity):
        if (collection,identity) in originals:
            path,b=originals[collection,identity]
            if path in auth and identity in auth[path].get(collection,{}):return auth[path],b['pointer']
        for doc in auth.values():
            if identity in doc.get(collection,{}):return doc,[collection,identity]
        return None,None
    def target(row):
        wanted=row.get('project_id') or row.get('domain_id')
        return next((doc for doc in auth.values() if doc['id']==wanted and bool(doc.get('domain'))==bool(row.get('project_id'))),None)
    # Remove objects first. Raw source references are cleaned below.
    deleted={name:set() for name in ('users','roles','loops')}
    for (name,identity),(path,b) in originals.items():
        if name in deleted and identity not in records[name]:
            
            for doc in auth.values():doc.get(name,{}).pop(identity,None)
            deleted[name].add(identity)
    for name in ('users','roles','loops'):
        for identity,row in records[name].items():
            old=originals.get((name,identity))
            if old:
                path,b=old;doc,_=locate(name,identity)
                obj=copy.deepcopy(doc[name][identity] if doc else baseline_documents[path][name][identity])
                scope=baseline_documents[path]
                expected={'domain_id':scope.get('domain') or scope['id'],'project_id':scope['id'] if scope.get('domain') else None}
                moved=any(row.get(field)!=value for field,value in expected.items())
                if moved:
                    destination=target(row)
                    if destination is None:issues.append(f'Unknown target scope: {name}/{identity}');continue
                    if doc:doc.get(name,{}).pop(identity,None)
                    doc=destination
                if doc is None:issues.append(f'Missing containing scope: {name}/{identity}');continue
                doc.setdefault(name,{})[identity]=obj
                for field,route in b['mapping'].items():
                    if row[field]!=b['baseline'][field]:assign(obj,route,row[field])
            else:
                doc=target(row)
                if doc is None:issues.append(f'Choose an exported domain/project for {name}/{identity}');continue
                obj={'id':identity,'name':row.get('name') or identity}
                if name=='roles':obj.update(users={},layout={})
                if name=='loops':
                    if not row.get('multicast_ip') or not row.get('multicast_port'):issues.append(f'Multicast address and port required: {identity}')
                    obj.update(multicast={'host':row.get('multicast_ip'),'port':row.get('multicast_port')},roles={})
                doc.setdefault(name,{})[identity]=obj
            if name=='users':
                if identity in passwords:obj['password']=copy.deepcopy(passwords[identity])
                if not isinstance(obj.get('password'),dict) or not obj['password'].get('hash') or not obj['password'].get('salt'):issues.append(f'Set a password before exporting user {identity}')
    # Existing membership payloads may contain administrator flags; retain them.
    for (name,identity),(path,b) in originals.items():
        if name=='user_roles':
            old=b['baseline'];current=records[name].get(identity)
            if current and (current['role_id'],current['user_id'])==(old['role_id'],old['user_id']):continue
            doc,pointer=locate('roles',old['role_id'])
            if doc and old['role_id'] in doc.get('roles',{}):doc['roles'][old['role_id']].get('users',{}).pop(old['user_id'],None)
    for identity,row in records['user_roles'].items():
        doc,pointer=locate('roles',row['role_id'])
        if not doc:issues.append('Unknown membership role: '+row['role_id']);continue
        doc['roles'][row['role_id']].setdefault('users',{}).setdefault(row['user_id'],False)
    # Remove old permission tuples when deleted or reassigned.
    for (name,identity),(path,b) in originals.items():
        if name!='permissions':continue
        old=b['baseline'];now=records[name].get(identity)
        if now and (now['role_id'],now['loop_id'])==(old['role_id'],old['loop_id']):continue
        doc,_=locate('loops',old['loop_id'])
        if doc and old['loop_id'] in doc.get('loops',{}):
            loop=doc['loops'][old['loop_id']];loop.get('roles',{}).pop(old['role_id'],None);loop.get('sip',{}).get('roles',{}).pop(old['role_id'],None)
    for identity,row in records['permissions'].items():
        doc,_=locate('loops',row['loop_id'])
        if not doc:issues.append('Unknown permission loop: '+row['loop_id']);continue
        loop=doc['loops'][row['loop_id']];rid=row['role_id'];roles=loop.setdefault('roles',{})
        old=originals.get(('permissions',identity));baseline=old[1]['baseline'] if old else None
        if not baseline or any(row[k]!=baseline[k] for k in ('listen','talk','role_id','loop_id')):
            if row['listen']:roles[rid]=bool(row['talk'])
            else:roles.pop(rid,None)
        flags=tuple(bool(row[k]) for k in ('sip_call','sip_answer','sip_end'))
        previous=tuple(bool(baseline[k]) for k in ('sip_call','sip_answer','sip_end')) if baseline else (False,False,False)
        if flags!=previous or (baseline and (row['role_id'],row['loop_id'])!=(baseline['role_id'],baseline['loop_id'])):
            if flags not in ((False,False,False),(False,True,True),(True,True,True)):
                issues.append('OPENVOCS cannot represent this combination of SIP actions: '+identity);continue
            if any(flags):loop.setdefault('sip',{}).setdefault('roles',{})[rid]=flags[0]
            else:loop.get('sip',{}).get('roles',{}).pop(rid,None)
    for name,field in [('role_layouts','positions'),('domain_layouts','settings')]:
        for (kind,identity),(path,b) in originals.items():
            if kind!=name:continue
            current=records[name].get(identity);old=b['baseline']
            if name=='role_layouts':
                doc,_=locate('roles',old['role_id'])
                if doc and old['role_id'] in doc.get('roles',{}):
                    if current is None or current['role_id']!=old['role_id']:doc['roles'][old['role_id']].pop('layout',None)
            else:
                original_id=baseline_documents[path]['id'];doc=next((d for d in auth.values() if d['id']==original_id),None)
                if doc and (current is None or current['name']!=old['name'] or current['domain_id']!=old['domain_id']):doc.get('layout',{}).pop(b['pointer'][-1],None)
        for identity,row in records[name].items():
            old=originals.get((name,identity));baseline=old[1]['baseline'] if old else None
            if baseline and all(row.get(k)==v for k,v in baseline.items()):continue
            if name=='role_layouts':
                doc,_=locate('roles',row['role_id'])
                if doc:doc['roles'][row['role_id']]['layout']=copy.deepcopy(row['positions'])
                else:issues.append('Unknown role for native layout: '+identity)
            else:
                if baseline and row['domain_id']==baseline['domain_id']:
                    original_id=baseline_documents[old[0]]['id'];doc=next((d for d in auth.values() if d['id']==original_id),None)
                else:doc=next((d for d in auth.values() if d['id']==row['domain_id'] and not d.get('domain')),None)
                if doc and row.get('name'):doc.setdefault('layout',{})[row['name']]=copy.deepcopy(row['settings'])
                else:issues.append('Domain and name required for native layout: '+identity)
    for doc in auth.values():
        for role in doc.get('roles',{}).values():
            for uid in deleted['users']:role.get('users',{}).pop(uid,None)
            for lid in deleted['loops']:role.get('layout',{}).pop(lid,None)
        for loop in doc.get('loops',{}).values():
            for rid in deleted['roles']:
                loop.get('roles',{}).pop(rid,None);loop.get('sip',{}).get('roles',{}).pop(rid,None)
    def references(docs):
        result=set()
        for doc in docs.values():
            for rid,role in doc.get('roles',{}).items():
                result.update(('user',rid,uid) for uid in role.get('users',{}))
                if isinstance(role.get('layout',{}),dict):result.update(('loop',rid,lid) for lid in role.get('layout',{}))
            for lid,loop in doc.get('loops',{}).items():result.update(('role',lid,rid) for rid in set(loop.get('roles',{}))|set(loop.get('sip',{}).get('roles',{})))
        return result
    inherited=references(baseline_documents or {})
    known={kind:{identity for doc in auth.values() for identity in doc.get(kind,{})} for kind in ('users','roles','loops')}
    for doc in auth.values():
        for rid,role in doc.get('roles',{}).items():
            for uid in role.get('users',{}):
                if uid not in known['users'] and ('user',rid,uid) not in inherited:issues.append(f'Unknown user {uid} in role {rid}')
            positions=role.get('layout',{})
            if not isinstance(positions,dict):issues.append('Role layout must be an object: '+rid);continue
            for lid,items in positions.items():
                if lid not in known['loops'] and ('loop',rid,lid) not in inherited:issues.append(f'Unknown loop {lid} in role layout {rid}')
                if not isinstance(items,list) or any(not isinstance(p,dict) or any(type(p.get(k)) is not int or p[k]<1 for k in ('page','row','column')) for p in items):
                    issues.append('Invalid role layout positions: '+rid)
        for lid,loop in doc.get('loops',{}).items():
            for rid in set(loop.get('roles',{}))|set(loop.get('sip',{}).get('roles',{})):
                if rid not in known['roles'] and ('role',lid,rid) not in inherited:issues.append(f'Unknown role {rid} in loop {lid}')
    return issues
