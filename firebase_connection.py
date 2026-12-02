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

def start_connection_check(app):
    def check():
        try:
            status = verify_connection()
        except Exception:
            status = 'check_unavailable'
        app.logger.warning('Firebase connection check: %s',status)
    # This optional diagnostic cannot block web startup or alter school records.
    Thread(target=check,name='firebase-connection-check',daemon=True).start()
