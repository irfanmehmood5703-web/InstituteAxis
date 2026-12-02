"""Firebase management primitives for a centrally provisioned school project.

No automatic calls on import. The caller must provide an explicitly assigned
project, serialize provisioning for that project, and persist its assignment.
Only Android client configuration is returned to a builder, never credentials.
"""
import base64
import json
import re
import time
from urllib.parse import urlencode, quote
from pathlib import Path
from urllib.error import HTTPError
from firebase_connection import SECRET, TOKEN_URL, _json_request
import jwt

BASE = 'https://firebase.googleapis.com/v1beta1/'
ROLES = ('parents', 'teacher', 'owner', 'sms')
PROJECT = re.compile(r'[a-z][a-z0-9-]{4,29}')
SCHOOL = re.compile(r'[a-f0-9]{32}')


class ProvisioningError(RuntimeError):
    pass


def package_names(school_key):
    if not isinstance(school_key, str) or not SCHOOL.fullmatch(school_key):
        raise ValueError('Invalid school scope')
    return {role: 'com.schoolflow.schools.s'+school_key+'.'+role+'.test' for role in ROLES}


class FirebaseManagement:
    def __init__(self, credential_path=SECRET, *, write=False):
        self.path = Path(credential_path)
        self.write = write
        self.token = None
        self.expires = 0

    def _authenticate(self):
        now = int(time.time())
        if self.token and now < self.expires-60:
            return self.token
        try:
            with self.path.open('rb') as f:
                raw = f.read(65537)
            if len(raw)>65536:
                raise ValueError()
            cfg = json.loads(raw)
            if cfg.get('type')!='service_account' or cfg.get('token_uri')!=TOKEN_URL:
                raise ValueError()
            scope = 'https://www.googleapis.com/auth/firebase' + ('' if self.write else '.readonly')
            assertion = jwt.encode({'iss':cfg['client_email'],'aud':TOKEN_URL,'scope':scope,'iat':now,'exp':now+300},cfg['private_key'],algorithm='RS256')
            response = _json_request(TOKEN_URL,urlencode({'grant_type':'urn:ietf:params:oauth:grant-type:jwt-bearer','assertion':assertion}).encode(),{'Content-Type':'application/x-www-form-urlencoded'})
            self.token = response['access_token']
            self.expires = now + min(3600, int(response.get('expires_in',300)))
            return self.token
        except HTTPError as exc:
            raise ProvisioningError('Firebase authentication HTTP '+str(exc.code)) from None
        except Exception:
            raise ProvisioningError('Firebase credentials or authentication unavailable') from None

    def request(self, path, body=None):
        if body is not None and not self.write:
            raise ProvisioningError('Firebase write access not enabled')
        headers={'Authorization':'Bearer '+self._authenticate(),'Accept':'application/json'}
        data=None
        if body is not None:
            headers['Content-Type']='application/json'
            data=json.dumps(body).encode()
        try:
            return _json_request(BASE+path,data,headers)
        except HTTPError as exc:
            raise ProvisioningError('Firebase management HTTP '+str(exc.code)) from None
        except Exception:
            raise ProvisioningError('Firebase management unavailable') from None

    def pages(self, path, field):
        items=[];token=''
        seen=set()
        while True:
            page=self.request(path+'?'+urlencode({'pageSize':100,**({'pageToken':token} if token else {})}))
            items.extend(page.get(field,[]))
            token=page.get('nextPageToken','')
            if not token:
                return items
            if token in seen or len(seen)>=100:
                raise ProvisioningError('Invalid Firebase pagination')
            seen.add(token)

    def project_inventory(self, project):
        if not isinstance(project,str) or not PROJECT.fullmatch(project):
            raise ValueError('Invalid assigned Firebase project')
        info=self.request('projects/'+project)
        if info.get('projectId')!=project:
            raise ProvisioningError('Firebase project mismatch')
        return self.pages('projects/'+project+':searchApps','apps')

    def plan(self, project, school_key):
        packages=package_names(school_key)
        inventory=self.project_inventory(project)
        android=self.pages('projects/'+project+'/androidApps','apps')
        matched={}
        for role,package in packages.items():
            rows=[a for a in android if a.get('packageName')==package]
            if len(rows)>1:
                raise ProvisioningError('Duplicate Firebase Android package')
            if rows:
                matched[role]=rows[0]
        missing=[r for r in packages if r not in matched]
        if len(inventory)+len(missing)>30:
            raise ProvisioningError('Assigned Firebase project app quota reached; assign a new project before building')
        # A school project cannot silently be shared with unrelated branded schools.
        if any(a.get('packageName','').startswith('com.schoolflow.schools.s') and not a['packageName'].startswith('com.schoolflow.schools.s'+school_key+'.') for a in android):
            raise ProvisioningError('Assigned Firebase project contains another school')
        return packages,matched,missing

    def ensure_android_apps(self, project, school_key):
        if not self.write:
            raise ProvisioningError('Firebase write access not enabled')
        packages,matched,missing=self.plan(project,school_key)
        for role in missing:
            # Re-read immediately before each creation; retrying never blindly creates a duplicate.
            _, existing, still_missing=self.plan(project,school_key)
            if role not in still_missing:
                continue
            op=self.request('projects/'+project+'/androidApps',{'packageName':packages[role],'displayName':'InstituteAxis '+role})
            if op.get('done'):
                if op.get('error'):raise ProvisioningError('Firebase registration failed; review before retry')
                continue
            # Operation names are opaque and can contain multiple path segments.
            # Never follow a URL supplied by the API; only poll fixed-host safe paths.
            name=op.get('name','')
            safe_name=(isinstance(name,str) and len(name)<=1024 and
                       re.fullmatch(r'(?:projects/[A-Za-z0-9_-]+/)?operations/[A-Za-z0-9_./:=-]+',name)
                       and all(part not in ('','.','..') for part in name.split('/')))
            confirmed=False
            for attempt in range(20):
                time.sleep(min(5,1+attempt))
                # Firebase can delete a completed operation before we read it.
                # The authoritative Android inventory is the success condition.
                _, visible, outstanding=self.plan(project,school_key)
                if role in visible:
                    confirmed=True
                    break
                if safe_name and not op.get('done'):
                    try:
                        op=self.request(name)
                    except ProvisioningError as exc:
                        if str(exc)!='Firebase management HTTP 404':raise
                        safe_name=False
                    if op.get('error'):
                        raise ProvisioningError('Firebase registration failed; review before retry')
            if not confirmed:
                raise ProvisioningError('Firebase registration not yet visible; recheck before retry')
        _,matched,missing=self.plan(project,school_key)
        if missing:
            raise ProvisioningError('Firebase registration not yet visible; recheck before retry')
        configs={}
        for role,app in matched.items():
            app_id=app.get('appId','')
            if not isinstance(app_id,str) or not 1<=len(app_id)<=200 or not re.fullmatch(r'[A-Za-z0-9_.:-]+',app_id):
                raise ProvisioningError('Invalid Firebase app ID')
            data=self.request('projects/'+project+'/androidApps/'+quote(app_id,safe=':')+'/config')
            try:
                config=json.loads(base64.b64decode(data['configFileContents'],validate=True))
                if config['project_info']['project_id']!=project or not any(c['client_info']['android_client_info']['package_name']==packages[role] and c['client_info']['mobilesdk_app_id']==app_id for c in config['client']):
                    raise ValueError()
            except Exception:
                raise ProvisioningError('Firebase Android config mismatch') from None
            configs[role]=config
        return configs
