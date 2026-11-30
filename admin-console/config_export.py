"""Structural native export for domain/project documents and SIP line sets."""
import copy
import re
from sqlalchemy import select
from app import tables

HANDLED={'domains','projects','sip_gateways','sip_lines'}

def structure(conn,documents,bindings,originals):
    issues=[];rows={kind:{r['id']:dict(r) for r in conn.execute(select(tables[kind])).mappings()} for kind in HANDLED}
    bound={(b['collection'],b['id']):(path,b) for path,items in bindings.items() for b in items if b['collection'] in HANDLED}
    def safe(value):return isinstance(value,str) and bool(re.fullmatch(r'[A-Za-z0-9_.@-]+',value)) and value not in ('.','..')
    for kind in ('domains','projects'):
        for identity,row in rows[kind].items():
            if not safe(identity):issues.append('Domain/project ID cannot be used as a configuration path: '+identity);continue
            parent=row.get('domain_id')
            if kind=='projects' and parent not in rows['domains']:issues.append('Project domain does not exist: '+identity);continue
            old=bound.get((kind,identity))
            target=f'db/auth/{parent}/{identity}/config.json' if parent else f'db/auth/{identity}/config.json'
            if old:
                path,b=old;doc=copy.deepcopy(originals[path])
                if row.get('name')!=b['baseline'].get('name'):doc['name']=row.get('name') or identity
                if path!=target:documents.pop(path,None)
            else:doc={'id':identity,'name':row.get('name') or identity,'users':{},'roles':{},'loops':{}}
            if parent:doc['domain']=parent
            documents[target]=doc
        for (entity,identity),(path,b) in bound.items():
            if entity==kind and identity not in rows[kind]:documents.pop(path,None)
    return issues

def sip(conn,documents,bindings,originals):
    issues=[]
    gateways={r['id']:dict(r) for r in conn.execute(select(tables['sip_gateways'])).mappings()}
    lines=list(conn.execute(select(tables['sip_lines'])).mappings())
    bound={(b['collection'],b['id']):(p,b) for p,items in bindings.items() for b in items if b['collection'] in ('sip_gateways','sip_lines')}
    for gid,gateway in gateways.items():
        old=bound.get(('sip_gateways',gid))
        if old:path,b=old;doc=copy.deepcopy(originals[path])
        else:
            node=gateway.get('node_id')
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',node or '') or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',gid):issues.append('Unsafe gateway/node ID');continue
            path=f'nodes/{node}/gateways/{gid}/sip.json';doc={'media_port':51000}
        for field in ('backend_host','backend_port','sip_host','sip_port','ptime_ms','media_host','media_source_host','multicast_interface'):
            value=gateway.get(field)
            if not old or value!=b['baseline'].get(field,20 if field=='ptime_ms' else None):
                if value is None:doc.pop(field,None)
                else:doc[field]=value
        selected={line['id']:line for line in lines if line['gateway_id']==gid}
        # Port allocation is explicit per line; the old shared base is obsolete.
        doc.pop('rtp_port',None)
        ordered=[line['id'] for line in doc.get('lines',[]) if line['id'] in selected]
        ordered+=sorted(set(selected)-set(ordered));result=[]
        for identity in ordered:
            line=selected[identity];old_line=bound.get(('sip_lines',identity));existing=None
            if old_line:
                source,binding=old_line;existing=originals[source]['lines'][binding['pointer'][-1]]
            native=copy.deepcopy(existing) if existing else {'id':identity}
            for field in ('name','loop_id','mode','enabled','extension','target_uri','media_port','rtp_port','rtcp_mux','dial_timeout_seconds','answer_timeout_seconds','retry_delay_seconds'):
                value=line.get(field)
                if existing is not None and value==binding['baseline'].get(field,'no' if field=='rtcp_mux' else None):continue
                if value is None:native.pop(field,None)
                else:native[field]=value
            if native.get('rtp_port') is None:issues.append('Explicit RTP port is required: '+identity)
            native.setdefault('rtcp_mux','no')
            mode=native.get('mode','')
            if mode.startswith('incoming') and not native.get('extension'):issues.append('SIP extension is required even on disabled lines: '+identity)
            if mode.startswith('outgoing') and not str(native.get('target_uri','')).startswith('sip:'):issues.append('SIP target is required even on disabled lines: '+identity)
            result.append(native)
        if not result:issues.append('Gateway must have at least one configured line (disable it instead): '+gid)
        doc['lines']=result;documents[path]=doc
    for (kind,identity),(path,b) in bound.items():
        if kind=='sip_gateways' and identity not in gateways:documents.pop(path,None)
    known_loops={r[0] for r in conn.execute(select(tables['loops'].c.id))}
    for path,doc in documents.items():
        if path.endswith('sip.json'):
            for line in doc.get('lines',[]):
                if line.get('loop_id') not in known_loops:issues.append('SIP line references an unknown loop: '+line.get('id','?'))
    return issues
