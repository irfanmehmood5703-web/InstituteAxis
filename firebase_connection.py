"""Read-only Firebase connection verification. Never log credentials or API bodies."""
import json
import re
import time
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
import jwt

SECRET = Path('/etc/secrets/firebase-service-account.json')
TOKEN_URL = 'https://oauth2.googleapis.com/token'
SCOPE = 'https://www.googleapis.com/auth/firebase.readonly'

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def _json_request(url, data=None, headers=None):
    request = Request(url, data=data, headers=headers or {})
    with build_opener(NoRedirect()).open(request, timeout=5) as response:
        raw = response.read(262145)
        if len(raw) > 262144:
            raise ValueError('Response too large')
        return json.loads(raw)

def verify_connection(path=SECRET):
    if not path.is_file():
        return 'secret_missing'
    try:
        with path.open('rb') as f:
            raw = f.read(65537)
        if len(raw)>65536:
            return 'secret_invalid'
        cfg = json.loads(raw)
        if not isinstance(cfg, dict) or cfg.get('type') != 'service_account' or cfg.get('token_uri') != TOKEN_URL:
            return 'secret_invalid'
        project = cfg.get('project_id','')
        email = cfg.get('client_email','')
        if not isinstance(project,str) or not re.fullmatch(r'[a-z][a-z0-9-]{4,29}',project) or not isinstance(email,str) or not email.endswith('@'+project+'.iam.gserviceaccount.com'):
            return 'secret_invalid'
        now = int(time.time())
        assertion = jwt.encode({'iss':email,'scope':SCOPE,'aud':TOKEN_URL,'iat':now,'exp':now+300},cfg['private_key'],algorithm='RS256')
    except Exception:
        return 'secret_invalid'
    try:
        token = _json_request(TOKEN_URL,urlencode({'grant_type':'urn:ietf:params:oauth:grant-type:jwt-bearer','assertion':assertion}).encode(),{'Content-Type':'application/x-www-form-urlencoded'})['access_token']
    except HTTPError as exc:
        return 'authentication_http_'+str(exc.code)
    except Exception:
        return 'authentication_unavailable'
    try:
        result = _json_request('https://firebase.googleapis.com/v1beta1/projects/'+project,headers={'Authorization':'Bearer '+token,'Accept':'application/json'})
        return 'connected_read_only' if result.get('projectId') == project else 'project_mismatch'
    except HTTPError as exc:
        return 'management_http_'+str(exc.code)
    except Exception:
        return 'management_unavailable'

def verify_permissions(path=SECRET):
    """Read-only IAM diagnostic; never creates resources or changes IAM."""
    if not path.is_file():
        return 'secret_missing'
    try:
        with path.open('rb') as f:
            raw=f.read(65537)
        if len(raw)>65536:
            return 'secret_invalid'
        cfg=json.loads(raw)
        project=cfg.get('project_id','')
        if cfg.get('type')!='service_account' or cfg.get('token_uri')!=TOKEN_URL or not re.fullmatch(r'[a-z][a-z0-9-]{4,29}',project):
            return 'secret_invalid'
        now=int(time.time())
        assertion=jwt.encode({'iss':cfg['client_email'],'scope':'https://www.googleapis.com/auth/cloud-platform.read-only','aud':TOKEN_URL,'iat':now,'exp':now+300},cfg['private_key'],algorithm='RS256')
        token=_json_request(TOKEN_URL,urlencode({'grant_type':'urn:ietf:params:oauth:grant-type:jwt-bearer','assertion':assertion}).encode(),{'Content-Type':'application/x-www-form-urlencoded'})['access_token']
        headers={'Authorization':'Bearer '+token,'Accept':'application/json','Content-Type':'application/json'}
        url='https://cloudresourcemanager.googleapis.com/v3/projects/'+project
        info=_json_request(url,headers=headers)
        wanted=['firebase.clients.create','firebase.clients.get','firebase.clients.list','cloudmessaging.messages.create']
        granted=set(_json_request(url+':testIamPermissions',json.dumps({'permissions':wanted}).encode(),headers).get('permissions',[]))
        parent=info.get('parent','')
        parent_type='organization_or_folder' if isinstance(parent,str) and re.fullmatch(r'(organizations|folders)/[0-9]+',parent) else 'none_or_unavailable'
        return 'android_registration='+('granted' if set(wanted[:3])<=granted else 'missing')+'; fcm_send='+('granted' if wanted[3] in granted else 'missing')+'; project_parent='+parent_type
    except HTTPError as exc:
        return 'iam_http_'+str(exc.code)
    except Exception:
        return 'iam_check_unavailable'


def start_connection_check(app):
    def check():
        try:
            status = verify_connection()
        except Exception:
            status = 'check_unavailable'
        app.logger.warning('Firebase connection check: %s',status)
        if status=='connected_read_only':
            app.logger.warning('Firebase permission check: %s',verify_permissions())
    # This optional diagnostic cannot block web startup or alter school records.
    Thread(target=check,name='firebase-connection-check',daemon=True).start()
