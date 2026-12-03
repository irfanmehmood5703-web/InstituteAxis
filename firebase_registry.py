"""Central, opt-in Firebase registration. Client configuration only, never service credentials."""
import json,os,re,time
from threading import Thread, Lock
from pathlib import Path
from sqlalchemy import text
from firebase_connection import SECRET
from firebase_provisioning import FirebaseManagement, ProvisioningError, PROJECT

def configure_firebase_registry(app,db):
    School=app.extensions['identity_models']['institute']
    class Assignment(db.Model):
        __bind_key__=app.extensions.get('identity_bind_key')
        __tablename__='firebase_school_assignment'
        __table_args__={'info':{'identity_control':True}}
        school_key=db.Column(db.String(32),primary_key=True)
        project_id=db.Column(db.String(30),unique=True,nullable=False)
        configs=db.Column(db.JSON,nullable=False,default=dict)
        state=db.Column(db.String(20),nullable=False,default='pending')
        updated=db.Column(db.Float,nullable=False,default=time.time)

    def configured_assignments():
        # Central administrator configuration only; school owners cannot choose a project.
        raw=os.environ.get('FIREBASE_PROJECT_ASSIGNMENTS','{}')
        if len(raw)>65536:raise ValueError('Firebase assignment configuration too large')
        result=json.loads(raw)
        if not isinstance(result,dict) or any(not isinstance(k,str) or not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{2,39}',k) or not isinstance(v,str) or not PROJECT.fullmatch(v) for k,v in result.items()):
            raise ValueError('Invalid Firebase project assignments')
        pilot=os.environ.get('FIREBASE_PILOT_INSTITUTE','').strip().upper()
        if pilot:
            if not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{2,39}',pilot):raise ValueError('Invalid pilot institute')
            with SECRET.open('rb') as f:raw=f.read(65537)
            if len(raw)>65536:raise ValueError('Invalid Firebase credential size')
            project=json.loads(raw).get('project_id','')
            if not isinstance(project,str) or not PROJECT.fullmatch(project):raise ValueError('Invalid pilot project')
            if pilot in result and result[pilot]!=project:raise ValueError('Conflicting pilot project')
            result[pilot]=project
        if len(set(result.values()))!=len(result):raise ValueError('A Firebase project may belong to only one school')
        return result

    def credentials_for(project):
        if not isinstance(project,str) or not PROJECT.fullmatch(project):
            raise ValueError('Invalid Firebase project')
        # A target can grant the central identity access, or use a separately
        # secured per-project credential. Neither key is exposed to the builder.
        dedicated=Path('/etc/secrets')/('firebase-'+project+'.json')
        return dedicated if dedicated.is_file() else SECRET

    def reconcile():
        with app.app_context():
            engine=app.extensions['identity_helpers']['control_engine']()
            if engine.dialect.name!='postgresql':
                app.logger.warning('Firebase registry: production PostgreSQL required')
                return
            # One centrally serialized provisioning pass across all web instances.
            with engine.connect() as conn:
                if not conn.execute(text('SELECT pg_try_advisory_lock(715932801)')).scalar():
                    return
                try:
                    assignments=configured_assignments()
                    for code,project in sorted(assignments.items()):
                        school=School.query.filter_by(code=code,active=True).first()
                        if not school:
                            app.logger.warning('Firebase registry: institute not found')
                            continue
                        key=school.storage_key
                        row=db.session.get(Assignment,key)
                        if row and row.project_id!=project:
                            app.logger.warning('Firebase registry %s: assignment change refused',code)
                            continue
                        other=Assignment.query.filter_by(project_id=project).first()
                        if other and other.school_key!=key:
                            app.logger.warning('Firebase registry %s: project already assigned',code)
                            continue
                        if not row:
                            row=Assignment(school_key=key,project_id=project,state='pending',configs={})
                            db.session.add(row);db.session.commit()
                        if row.state=='ready' and set(row.configs)=={'parents','teacher','owner','sms'}:
                            app.logger.warning('Firebase registry %s: four Android apps already registered',code)
                            continue
                        try:
                            manager=FirebaseManagement(credential_path=credentials_for(project),write=True)
                            configs=manager.ensure_android_apps(project,key)
                            row.configs=configs;row.state='ready';row.updated=time.time()
                            db.session.commit()
                            app.logger.warning('Firebase registry %s: four Android apps registered and verified',code)
                        except ProvisioningError as exc:
                            db.session.rollback()
                            row=db.session.get(Assignment,key);row.state='review';row.updated=time.time();db.session.commit()
                            # ProvisioningError is deliberately restricted to fixed status strings.
                            app.logger.warning('Firebase registry %s: %s',code,str(exc))
                        except Exception:
                            db.session.rollback()
                            app.logger.warning('Firebase registry %s: registration unavailable',code)
                except Exception:
                    db.session.rollback()
                    app.logger.warning('Firebase registry: configuration or database unavailable')
                finally:
                    db.session.remove()
                    conn.execute(text('SELECT pg_advisory_unlock(715932801)'))

    started=Lock()
    def start():
        if os.environ.get('FIREBASE_ENABLE_REGISTRATION')!='1' or not started.acquire(blocking=False):return
        def loop():
            # Reconcile new assignments and transient failures without a new deployment.
            while True:
                try:reconcile()
                except Exception:app.logger.warning('Firebase registry: reconciliation unavailable')
                time.sleep(600)
        Thread(target=loop,name='firebase-registry',daemon=True).start()

    def ready(school_key):
        row=db.session.get(Assignment,school_key)
        return row if row and row.state=='ready' and set(row.configs)=={'parents','teacher','owner','sms'} else None

    app.extensions['firebase_registry']=dict(start=start,ready=ready,model=Assignment,credentials_for=credentials_for)
