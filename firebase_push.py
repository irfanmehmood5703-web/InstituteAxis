"""Tenant-scoped, durable FCM wake queue. No school data or login credentials in FCM."""
import base64,hashlib,json,os,re,time
from threading import Thread,Lock
from urllib.parse import urlencode
from urllib.error import HTTPError
from cryptography.fernet import Fernet
from sqlalchemy import text,select,update,delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from flask import request,g,has_request_context
from firebase_connection import TOKEN_URL,_json_request
from firebase_provisioning import PROJECT
import jwt

TOKEN=re.compile(r'[A-Za-z0-9_:.~-]{20,4096}')
INSTALL=re.compile(r'[a-f0-9]{32}')
ROLES={'parents','teacher','owner','sms'}
LEASE_SECONDS=30*86400
MIN_INTERVAL=60

class FcmSender:
    def __init__(self,path):
        self.path=path;self.token=None;self.expires=0
    def access_token(self):
        now=int(time.time())
        if self.token and now<self.expires-60:return self.token
        with self.path.open('rb') as f:raw=f.read(65537)
        if len(raw)>65536:raise ValueError('Invalid credential')
        cfg=json.loads(raw)
        if cfg.get('type')!='service_account' or cfg.get('token_uri')!=TOKEN_URL:raise ValueError('Invalid credential')
        assertion=jwt.encode({'iss':cfg['client_email'],'aud':TOKEN_URL,'scope':'https://www.googleapis.com/auth/firebase.messaging','iat':now,'exp':now+300},cfg['private_key'],algorithm='RS256')
        result=_json_request(TOKEN_URL,urlencode({'grant_type':'urn:ietf:params:oauth:grant-type:jwt-bearer','assertion':assertion}).encode(),{'Content-Type':'application/x-www-form-urlencoded'})
        self.token=result['access_token'];self.expires=now+min(3600,int(result.get('expires_in',300)))
        return self.token
    def send(self,project,token):
        if not PROJECT.fullmatch(project) or not TOKEN.fullmatch(token):return 'invalid'
        try:
            auth=self.access_token()
            body={'message':{'token':token,'data':{'action':'refresh'},'android':{'priority':'NORMAL','ttl':'300s','collapse_key':'school_refresh'}}}
            _json_request('https://fcm.googleapis.com/v1/projects/'+project+'/messages:send',json.dumps(body).encode(),{'Authorization':'Bearer '+auth,'Content-Type':'application/json'})
            return 'sent'
        except HTTPError as exc:
            try:
                data=json.loads(exc.read(32768))
                if any(d.get('errorCode')=='UNREGISTERED' for d in data.get('error',{}).get('details',[]) if isinstance(d,dict)):return 'invalid'
            except Exception:pass
            return 'retry'
        except Exception:return 'retry'

def configure_firebase_push(app,db):
    registry=app.extensions['firebase_registry']
    School=app.extensions['identity_models']['institute']
    Assignment=registry['model']
    class Device(db.Model):
        __bind_key__=app.extensions.get('identity_bind_key')
        __tablename__='firebase_push_device'
        __table_args__={'info':{'identity_control':True}}
        token_hash=db.Column(db.String(64),primary_key=True)
        school_key=db.Column(db.String(32),index=True,nullable=False)
        project_id=db.Column(db.String(30),nullable=False)
        role=db.Column(db.String(10),nullable=False)
        actor=db.Column(db.String(64),nullable=False)
        install=db.Column(db.String(64),nullable=False,index=True)
        encrypted_token=db.Column(db.LargeBinary,nullable=False)
        expires=db.Column(db.Float,nullable=False,index=True)
        pending_at=db.Column(db.Float,nullable=False,default=0)
        sent_at=db.Column(db.Float,nullable=False,default=0)
        next_attempt=db.Column(db.Float,nullable=False,default=0)
        failures=db.Column(db.Integer,nullable=False,default=0)
    table=Device.__table__
    def engine():return app.extensions['identity_helpers']['control_engine']()
    def cipher():return Fernet(base64.urlsafe_b64encode(hashlib.sha256(str(app.config['SECRET_KEY']).encode()+b'firebase-push-token-v1').digest()))
    def digest(v):return hashlib.sha256(v.encode()).hexdigest()
    def register(role,scope,actor):
        if os.environ.get('FIREBASE_ENABLE_PUSH')!='1':return
        if not has_request_context() or role not in ROLES or not re.fullmatch(r'[a-f0-9]{32}',scope) or not re.fullmatch(r'[a-f0-9]{64}',actor):return
        token=request.headers.get('X-InstituteAxis-Push-Token','')
        installation=request.headers.get('X-InstituteAxis-Push-Install','')
        if not TOKEN.fullmatch(token) or not INSTALL.fullmatch(installation):return
        if role!='sms':
            bound=app.extensions['mobile_client_helpers']['binding']()
            if not bound or bound.get('scope')!=scope or bound.get('kind')!=role:return
        assignment=registry['ready'](scope)
        if not assignment:return
        project=assignment.project_id
        now=time.time();key=digest(token);install=digest(installation)
        # Separate control connection: never commit or roll back an existing school transaction.
        with engine().begin() as conn:
            ins=pg_insert if conn.dialect.name=='postgresql' else sqlite_insert
            values=dict(token_hash=key,school_key=scope,project_id=project,role=role,actor=actor,install=install,encrypted_token=cipher().encrypt(token.encode()),expires=now+LEASE_SECONDS,pending_at=0,sent_at=0,next_attempt=0,failures=0)
            stmt=ins(table).values(**values)
            stmt=stmt.on_conflict_do_update(index_elements=['token_hash'],set_={'actor':actor,'expires':now+LEASE_SECONDS},where=(table.c.school_key==scope)&(table.c.project_id==project)&(table.c.role==role)&(table.c.install==install))
            changed=conn.execute(stmt).rowcount
            if changed:
                conn.execute(delete(table).where(table.c.school_key==scope,table.c.role==role,table.c.install==install,table.c.token_hash!=key))
    @app.after_request
    def queue_school_wake(response):
        if os.environ.get('FIREBASE_ENABLE_PUSH')!='1' or request.method not in ('POST','PUT','PATCH','DELETE') or not 200<=response.status_code<400:return response
        endpoint=request.endpoint or ''
        if endpoint.endswith(('native_notification_feed','heartbeat','logout','login')) or request.blueprint in ('identity','mobile_clients','school_apps','vendor','vendor_support'):return response
        identity=getattr(g,'school_identity',None) or getattr(g,'sms_school',None) or {}
        scope=identity.get('scope') if isinstance(identity,dict) and not identity.get('demo') else None
        if not scope:
            parent=getattr(g,'parent_school',None)
            scope=getattr(parent,'storage_key',None)
        if not isinstance(scope,str) or not re.fullmatch(r'[a-f0-9]{32}',scope):return response
        now=time.time()
        try:
            with engine().begin() as conn:
                conn.execute(update(table).where(table.c.school_key==scope,table.c.expires>now).values(pending_at=now))
        except Exception:app.logger.warning('Firebase wake queue unavailable')
        return response

    def dispatch():
        with app.app_context():
            eng=engine()
            if eng.dialect.name!='postgresql':return
            with eng.connect() as lock:
                if not lock.execute(text('SELECT pg_try_advisory_lock(715932802)')).scalar():return
                lock.commit()
                try:
                    now=time.time()
                    with eng.begin() as conn:
                        conn.execute(delete(table).where(table.c.expires<=now))
                        rows=conn.execute(select(table).where(table.c.expires>now,table.c.pending_at>table.c.sent_at,table.c.next_attempt<=now).order_by(table.c.next_attempt,table.c.pending_at).limit(40)).mappings().all()
                    senders={}
                    for row in rows:
                        school=School.query.filter_by(storage_key=row['school_key'],active=True).first()
                        assignment=db.session.get(Assignment,row['school_key'])
                        if not school or not assignment or assignment.state!='ready' or assignment.project_id!=row['project_id']:
                            result='invalid'
                        else:
                            try:
                                project=row['project_id']
                                if project not in senders:senders[project]=FcmSender(registry['credentials_for'](project))
                                result=senders[project].send(project,cipher().decrypt(row['encrypted_token']).decode())
                            except Exception:result='retry'
                        stamp=time.time()
                        with eng.begin() as conn:
                            q=table.c.token_hash==row['token_hash']
                            if result=='invalid':conn.execute(delete(table).where(q,table.c.install==row['install']))
                            elif result=='sent':conn.execute(update(table).where(q).values(sent_at=row['pending_at'],next_attempt=stamp+MIN_INTERVAL,failures=0))
                            else:
                                count=min(12,row['failures']+1)
                                conn.execute(update(table).where(q).values(failures=count,next_attempt=stamp+min(3600,30*2**count)))
                    if rows:app.logger.info('Firebase wake queue: processed %s device(s)',len(rows))
                finally:
                    db.session.remove()
                    lock.execute(text('SELECT pg_advisory_unlock(715932802)'));lock.commit()
    started=Lock()
    def start():
        if os.environ.get('FIREBASE_ENABLE_PUSH')!='1' or not started.acquire(blocking=False):return
        def loop():
            while True:
                try:dispatch()
                except Exception:app.logger.warning('Firebase wake dispatcher unavailable')
                time.sleep(10)
        Thread(target=loop,name='firebase-push',daemon=True).start()
    app.extensions['firebase_push']=dict(register=register,start=start,model=Device)
