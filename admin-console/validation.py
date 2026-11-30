"""Cross-field and cross-record validation of configuration drafts."""
import ipaddress
import re
from fastapi import HTTPException
from sqlalchemy import select

REQUIRED = {
 'projects':('domain_id',), 'spacecraft':('project_id',),
 'user_roles':('user_id','role_id'), 'permissions':('role_id','loop_id'),
 'profile_loops':('profile_id','loop_id'), 'user_profiles':('user_id','profile_id'),
 'role_profiles':('role_id','profile_id'), 'role_layouts':('role_id',),'domain_layouts':('domain_id','name'),
 'layout_items':('layout_id','loop_id','page','row','column'),
 'interfaces':('node_id',), 'services':('node_id',),
 'sip_gateways':('node_id',), 'sip_lines':('gateway_id','loop_id','mode','rtp_port'),
}

def fail(message,code=422):raise HTTPException(code,message)

def validate_values(name,data):
    if 'id' in data and data['id'] is not None and not data['id'].strip():fail('ID cannot contain only whitespace')
    for field in REQUIRED.get(name,()):
        if data.get(field) in (None,''):fail(field+' is required')
    if name=='permissions' and data.get('talk') and not data.get('listen'):fail('Talk permission requires listen permission')
    if name=='alarm_rules':
        if data.get('metric') not in ('cpu_percent','disk_free_percent','memory_used_percent','mixers_free','agent_available','voice_available'):fail('Unknown monitoring metric')
        if data.get('comparison') not in ('gt','lt','eq') or type(data.get('threshold')) is not int:fail('Choose gt, lt or eq and an integer threshold')
        if not data.get('node_id'):fail('Server is required')
    if name=='sip_gateways':
        if data.get('ptime_ms') is not None and (type(data['ptime_ms']) is not int or not 10<=data['ptime_ms']<=120 or data['ptime_ms']%10):fail('SIP packetization must be 10–120 ms in steps of 10 ms')
        for field in ('backend_host','sip_host','media_host','media_source_host','multicast_interface'):
            if data.get(field):
                try:
                    address=ipaddress.IPv4Address(data[field])
                    if address.is_multicast or address.is_unspecified or int(address)==0xffffffff:raise ValueError()
                except ValueError:fail(field+' must be a specific unicast IPv4 address')
    if name=='sip_lines':
        if data.get('rtcp_mux') not in (None,'no','yes','auto'):fail('RTCP multiplexing must be no, yes or auto')
        for field in ('dial_timeout_seconds','answer_timeout_seconds','retry_delay_seconds'):
            if data.get(field) is not None and not 1<=data[field]<=86400:fail(field+' must be 1–86400 seconds')
        if data.get('extension') and not re.fullmatch(r'[0-9A-Za-z_.-]+',data['extension']):fail('Extension contains unsupported characters')
        if data.get('target_uri') and (not data['target_uri'].startswith('sip:') or any(c.isspace() for c in data['target_uri'])):fail('Target must be an explicit sip: URI without whitespace')
        if data.get('media_port') is not None and data['media_port']<1024:fail('Media port must be 1024–65535')
        if data.get('rtp_port') is not None and (data['rtp_port']%2 or not 1024<=data['rtp_port']<=65534):fail('RTP base must be even and between 1024 and 65534')

def validate_relations(conn,tables,name,data,identity=None):
    if name=='loops' and data.get('multicast_ip'):
        t=tables[name];q=select(t.c.id).where(t.c.multicast_ip==data['multicast_ip'])
        if identity:q=q.where(t.c.id!=identity)
        if conn.execute(q).first():fail('This multicast address is already assigned to another loop; select a free address',409)
    pairs={'user_roles':('user_id','role_id'),'permissions':('role_id','loop_id'),
           'profile_loops':('profile_id','loop_id'),'user_profiles':('user_id','profile_id'),'role_profiles':('role_id','profile_id'),
           'role_layouts':('role_id',),'domain_layouts':('domain_id','name')}
    if name in pairs:
        t=tables[name]
        q=select(t.c.id).where(*(t.c[k]==data[k] for k in pairs[name]))
        if identity:q=q.where(t.c.id!=identity)
        if conn.execute(q).first():fail('This assignment already exists',409)
    if name=='layout_items':
        t=tables['layouts'];layout=conn.execute(select(t).where(t.c.id==data['layout_id']).with_for_update()).mappings().first()
        if layout:
            for field,limit in [('row','rows'),('column','columns')]:
                if layout[limit] and data[field]>layout[limit]:fail('Position exceeds layout '+limit)
            t=tables[name];q=select(t.c.id).where(*(t.c[k]==data[k] for k in ('layout_id','page','row','column')))
            if identity:q=q.where(t.c.id!=identity)
            if conn.execute(q).first():fail('Another loop already occupies this layout position',409)
    if name=='sip_lines':
        g=tables['sip_gateways'];gateway=conn.execute(select(g).where(g.c.id==data['gateway_id']).with_for_update()).mappings().first()
        if not gateway:return  # Foreign key validation returns the reference error.
        t=tables[name];q=select(t).where(t.c.gateway_id==data['gateway_id'])
        if identity:q=q.where(t.c.id!=identity)
        peers=list(conn.execute(q.with_for_update()).mappings())
        extension=data.get('extension') if data['mode'].startswith('incoming') else None
        media=data.get('media_port');rtp=data.get('rtp_port');sip=gateway['sip_port'] or 5060
        def contains(base,port):return base is not None and port is not None and base<=port<base+2
        if media==sip or contains(rtp,sip) or contains(rtp,media):fail('SIP, RTP and mixer receive ports overlap')
        for peer in peers:
            if peer['loop_id']==data['loop_id']:fail('This gateway already has a line for the selected loop',409)
            if extension and peer['mode'].startswith('incoming') and peer['extension']==extension:fail('Extension already exists on this gateway',409)
            if media is not None and peer['media_port']==media:fail('Mixer receive port already exists on this gateway',409)
            if rtp is not None and peer['rtp_port'] is not None and max(rtp,peer['rtp_port'])<min(rtp+2,peer['rtp_port']+2):fail('RTP/RTCP port pairs overlap on this gateway',409)
            if contains(rtp,peer['media_port']) or contains(peer['rtp_port'],media):fail('Mixer receive port overlaps an RTP/RTCP range',409)
