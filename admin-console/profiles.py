"""Compile presentation-only mission profiles. OPENVOCS permissions stay authoritative."""
from sqlalchemy import select,insert,delete,update
from fastapi import HTTPException,Depends
import uuid

def manifest(conn,tables):
    rows={name:[dict(r) for r in conn.execute(select(tables[name])).mappings()] for name in ('profiles','profile_loops','user_profiles','role_profiles','layouts','layout_items')}
    profiles=[]
    for p in rows['profiles']:
        loops=[r['loop_id'] for r in rows['profile_loops'] if r['profile_id']==p['id']]
        layouts=[]
        for layout in rows['layouts']:
            if layout['profile_id']!=p['id']:continue
            positions=[{k:i[k] for k in ('loop_id','page','row','column')} for i in rows['layout_items'] if i['layout_id']==layout['id']]
            layouts.append({'id':layout['id'],'name':layout['name'],'rows':layout['rows'] or 5,'columns':layout['columns'] or 6,'positions':positions})
        profiles.append({'id':p['id'],'name':p['name'] or p['id'],'project':p['project_id'],'loops':loops,
            'users':[r['user_id'] for r in rows['user_profiles'] if r['profile_id']==p['id']],
            'roles':[r['role_id'] for r in rows['role_profiles'] if r['profile_id']==p['id']], 'layouts':layouts})
    return {'schema_version':1,'profiles':profiles}

def routes(app,authorized,env):
    @app.get('/api/v1/profiles/manifest',dependencies=[Depends(authorized)])
    def get_manifest():
        with env.engine.connect() as c:return manifest(c,env.tables)
    @app.get('/api/v1/layout-editor/{identity}',dependencies=[Depends(authorized)])
    def get_layout(identity:str):
        t=env.tables
        with env.engine.connect() as c:
            layout=c.execute(select(t['layouts']).where(t['layouts'].c.id==identity)).mappings().first()
            if not layout:raise HTTPException(404,'Layout not found')
            allowed=list(c.execute(select(t['loops']).join(t['profile_loops'],t['loops'].c.id==t['profile_loops'].c.loop_id).where(t['profile_loops'].c.profile_id==layout['profile_id'])).mappings())
            items=list(c.execute(select(t['layout_items']).where(t['layout_items'].c.layout_id==identity)).mappings())
        return {'layout':dict(layout),'loops':[dict(r) for r in allowed],'items':[dict(r) for r in items]}
    @app.put('/api/v1/layout-editor/{identity}',dependencies=[Depends(authorized)])
    def set_layout(identity:str,data:dict):
        t=env.tables
        if type(data.get('version')) is not int or not isinstance(data.get('items'),list) or len(data['items'])>1000:raise HTTPException(422,'Invalid layout update')
        with env.engine.begin() as c:
            layout=c.execute(select(t['layouts']).where(t['layouts'].c.id==identity).with_for_update()).mappings().first()
            if not layout:raise HTTPException(404,'Layout not found')
            if layout['version']!=data['version']:raise HTTPException(409,'Layout changed; reload before saving')
            allowed=set(c.execute(select(t['profile_loops'].c.loop_id).where(t['profile_loops'].c.profile_id==layout['profile_id'])).scalars())
            cells=set();loops=set()
            for item in data['items']:
                if item.get('loop_id') not in allowed:raise HTTPException(422,'Loop is not part of this profile')
                if any(type(item.get(k)) is not int or item[k]<1 for k in ('page','row','column')):raise HTTPException(422,'Invalid position')
                if item['page']>100 or item['row']>(layout['rows'] or 5) or item['column']>(layout['columns'] or 6):raise HTTPException(422,'Position exceeds layout')
                cell=tuple(item[k] for k in ('page','row','column'))
                if cell in cells or item['loop_id'] in loops:raise HTTPException(409,'Duplicate position or loop')
                cells.add(cell);loops.add(item['loop_id'])
            c.execute(delete(t['layout_items']).where(t['layout_items'].c.layout_id==identity))
            for item in data['items']:c.execute(insert(t['layout_items']).values(id=str(uuid.uuid4()),version=1,layout_id=identity,**{k:item[k] for k in ('loop_id','page','row','column')}))
            c.execute(update(t['layouts']).where(t['layouts'].c.id==identity).values(version=data['version']+1))
            env.record(c,'arrange','layouts',identity,{'items':len(data['items'])})
        return {'ok':True,'version':data['version']+1}
