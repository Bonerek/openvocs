"""Individual console accounts, expiring opaque sessions and RBAC."""
import hashlib,secrets,time
from contextvars import ContextVar
from fastapi import HTTPException
from sqlalchemy import Table,Column,String,Integer,Boolean,JSON,ForeignKey,select,insert,update,delete

actor=ContextVar('admin_actor',default='bootstrap')
role=ContextVar('admin_role',default='admin')
attempts={}

def models(metadata):
    accounts=Table('adm_accounts',metadata,Column('id',String(36),primary_key=True),Column('username',String(128),unique=True,nullable=False),Column('name',String(256)),Column('role',String(20),nullable=False),Column('disabled',Boolean,nullable=False),Column('password',JSON,nullable=False))
    sessions=Table('adm_sessions',metadata,Column('digest',String(64),primary_key=True),Column('account_id',String(36),ForeignKey('adm_accounts.id',ondelete='CASCADE')),Column('expires',Integer,nullable=False))
    return accounts,sessions
def hash_password(password):
    if not isinstance(password,str) or not 12<=len(password)<=1024:raise HTTPException(422,'Administrator password must contain 12–1024 characters')
    salt=secrets.token_hex(24);iterations=310000
    return {'salt':salt,'iterations':iterations,'hash':hashlib.pbkdf2_hmac('sha256',password.encode(),salt.encode(),iterations).hex()}
def verify(password,stored):
    if not isinstance(password,str) or len(password)>1024:return False
    return secrets.compare_digest(hashlib.pbkdf2_hmac('sha256',password.encode(),stored['salt'].encode(),stored['iterations']).hex(),stored['hash'])
def current(engine,accounts,sessions,token):
    with engine.connect() as c:
        r=c.execute(select(accounts).join(sessions,accounts.c.id==sessions.c.account_id).where(sessions.c.digest==hashlib.sha256(token.encode()).hexdigest(),sessions.c.expires>int(time.time()),accounts.c.disabled==False)).mappings().first()
    if not r:raise HTTPException(401,'Session expired or invalid')
    return r
def login(engine,accounts,sessions,username,password,address):
    identity=(address,username);now=time.time();recent=[t for t in attempts.get(identity,[]) if now-t<60]
    if len(recent)>=5:raise HTTPException(429,'Too many login attempts; retry in one minute')
    attempts[identity]=recent+[now]
    with engine.begin() as c:
        row=c.execute(select(accounts).where(accounts.c.username==username,accounts.c.disabled==False)).mappings().first()
        valid=verify(password,row['password']) if row else verify(password,{'salt':'invalid-account','iterations':310000,'hash':'0'*64})
        if not row or not valid:raise HTTPException(401,'Invalid username or password')
        token=secrets.token_urlsafe(40);expires=int(now)+8*3600
        c.execute(delete(sessions).where(sessions.c.expires<int(now)))
        c.execute(insert(sessions).values(digest=hashlib.sha256(token.encode()).hexdigest(),account_id=row['id'],expires=expires))
    attempts.pop(identity,None)
    return {'token':token,'expires':expires,'account':{k:row[k] for k in ('id','username','name','role')}}

def routes(app,authorized,env):
    from fastapi import Depends,Request
    import uuid
    @app.post('/api/v1/auth/login')
    async def signin(data:dict,request:Request):
        result=login(env.engine,env.accounts,env.sessions,str(data.get('username','')),data.get('password',''),request.client.host)
        with env.engine.begin() as c:
            actor.set(result['account']['username']);env.record(c,'login','accounts',result['account']['id'],{})
        return result
    @app.get('/api/v1/auth/me',dependencies=[Depends(authorized)])
    def me():return {'username':actor.get(),'role':role.get()}
    @app.post('/api/v1/auth/logout',dependencies=[Depends(authorized)])
    async def logout(request:Request):
        token=request.headers.get('X-Admin-Token','')
        with env.engine.begin() as c:c.execute(delete(env.sessions).where(env.sessions.c.digest==hashlib.sha256(token.encode()).hexdigest()))
        return {'ok':True}
    @app.get('/api/v1/admin/accounts',dependencies=[Depends(authorized)])
    def listing():
        if role.get()!='admin':raise HTTPException(403,'Administrator role required')
        with env.engine.connect() as c:return [dict(r) for r in c.execute(select(env.accounts.c.id,env.accounts.c.username,env.accounts.c.name,env.accounts.c.role,env.accounts.c.disabled)).mappings()]
    @app.post('/api/v1/admin/accounts',dependencies=[Depends(authorized)],status_code=201)
    def create(data:dict):
        if data.get('role') not in ('admin','operator','viewer'):raise HTTPException(422,'Unknown administrator role')
        username=data.get('username')
        if not isinstance(username,str) or not username.strip() or len(username)>128:raise HTTPException(422,'Username required')
        identity=str(uuid.uuid4());password=hash_password(data.get('password'))
        from sqlalchemy.exc import IntegrityError
        try:
            with env.engine.begin() as c:
                c.execute(insert(env.accounts).values(id=identity,username=username,name=data.get('name') or username,role=data['role'],disabled=False,password=password))
                env.record(c,'create','accounts',identity,{'username':username,'role':data['role']})
        except IntegrityError:raise HTTPException(409,'Username already exists')
        return {'id':identity,'username':username}
    @app.put('/api/v1/admin/accounts/{identity}',dependencies=[Depends(authorized)])
    def edit(identity:str,data:dict):
        changes={k:v for k,v in data.items() if k in ('name','role','disabled')}
        if 'role' in changes and changes['role'] not in ('admin','operator','viewer'):raise HTTPException(422,'Invalid role')
        if 'disabled' in changes and type(changes['disabled']) is not bool:raise HTTPException(422,'disabled must be boolean')
        if 'password' in data:changes['password']=hash_password(data['password'])
        with env.engine.begin() as c:
            admins=list(c.execute(select(env.accounts).where(env.accounts.c.role=='admin',env.accounts.c.disabled==False).with_for_update()).mappings())
            old=c.execute(select(env.accounts).where(env.accounts.c.id==identity)).mappings().first()
            if not old:raise HTTPException(404,'Account not found')
            if old['role']=='admin' and not old['disabled'] and len(admins)<=1 and (changes.get('disabled') or changes.get('role','admin')!='admin'):raise HTTPException(409,'Cannot remove the last active administrator')
            c.execute(update(env.accounts).where(env.accounts.c.id==identity).values(**changes));c.execute(delete(env.sessions).where(env.sessions.c.account_id==identity))
            env.record(c,'update','accounts',identity,{'fields':list(changes)})
        return {'ok':True}
