"""School-issued parent inquiry links. Public requests can only create inquiries."""
import hashlib
import hmac
import json
import re
import secrets
import time
import unicodedata
from urllib.parse import unquote

from flask import Blueprint, abort, flash, g, make_response, redirect, request, session, url_for
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from school_clock import school_today


LINK_RE = re.compile(r'[0-9a-f]{48}')
TWENTY_FOUR_HOURS = 24 * 60 * 60


def choice_key(campus, class_name):
    return json.dumps([campus, class_name], ensure_ascii=False, separators=(',', ':'))


def school_link_name(name):
    """Readable URL segment, with no separators, controls or bidi overrides."""
    letters = []
    for char in unicodedata.normalize('NFKC', name).casefold():
        category = unicodedata.category(char)
        if category[0] in ('L', 'N') or (category[0] == 'M' and letters and letters[-1] != '-'):
            letters.append(char)
        elif char not in ('\u200c', '\u200d') and letters and letters[-1] != '-':
            letters.append('-')
    return ''.join(letters[:80]).rstrip('-') or 'school'


def configure_public_admission(app, db):
    public = Blueprint('public_admission', __name__, url_prefix='/apply')
    admin = Blueprint('public_admission_admin', __name__, url_prefix='/workspace')
    Institute = app.extensions['identity_models']['institute']
    identity = app.extensions['identity_helpers']
    setup = app.extensions['institute_setup_models']
    Settings = app.extensions['record_models']['settings']
    Workflow = app.extensions['ops_models']['workflow']
    Audit = app.extensions['ops_models']['audit']

    class PublicAdmissionLink(db.Model):
        __bind_key__ = app.extensions['identity_bind_key']
        __table_args__ = {'info': {'identity_control': True}}
        institute_id = db.Column(db.Integer, db.ForeignKey('identity_institute.id'), primary_key=True)
        token = db.Column(db.String(48), nullable=False, unique=True)
        enabled = db.Column(db.Boolean, nullable=False)

    class PublicAdmissionReceipt(db.Model):
        # No contact details in the short-lived replay check. This table is
        # private to one tenant and participates in the same inquiry transaction.
        digest = db.Column(db.String(64), primary_key=True)
        expires = db.Column(db.Integer, nullable=False, index=True)

    def owner_institute():
        scope = getattr(g, 'school_identity', None) or {}
        if scope.get('demo') or not scope.get('scope') or not session.get('owner_id') or getattr(g, 'staff_principal', None):
            return None
        return Institute.query.filter_by(id=session.get('institute_id'), storage_key=scope['scope'], active=True).first()

    def school_name(school):
        profile = db.session.get(setup['profile'], 1)
        return ((profile.data or {}).get('name') if profile else None) or school.name

    def admin_panel():
        school = owner_institute()
        if school is None:
            return None
        link = db.session.get(PublicAdmissionLink, school.id)
        if not link or not link.enabled:
            return {'enabled': False}
        name = school_name(school)
        args = {'token': link.token, 'school_slug': school_link_name(name)}
        path = url_for('public_admission.form', **args)
        # Use the established public address on Render; never turn the inbound
        # Host header into a shareable production link.
        base = app.config.get('PUBLIC_ADMISSION_ORIGIN')
        url = base.rstrip('/') + path if base else url_for('public_admission.form', **args, _external=True)
        # The limited slug contains no URL syntax; make Urdu names readable in
        # the copied link. The actual anchor uses the normal encoded path.
        return {'enabled': True, 'url': unquote(url), 'path': path, 'school_name': name}

    app.extensions['public_admission_panel'] = admin_panel

    @admin.post('/admission-inquiry-link')
    def change_link():
        school = owner_institute()
        if school is None:
            abort(403)
        identity['csrf']()
        action = request.form.get('action')
        if action not in ('enable', 'disable'):
            abort(400)
        insert = postgres_insert if identity['control_engine']().dialect.name == 'postgresql' else sqlite_insert
        if action == 'enable':
            token = secrets.token_hex(24)
            statement = insert(PublicAdmissionLink).values(institute_id=school.id, token=token, enabled=True)
            # Repeat clicks keep the current URL; re-enabling always replaces a disabled URL.
            db.session.execute(statement.on_conflict_do_update(
                index_elements=['institute_id'], set_={'token': token, 'enabled': True},
                where=PublicAdmissionLink.enabled.is_(False)))
        else:
            db.session.query(PublicAdmissionLink).filter_by(institute_id=school.id).update({'enabled': False})
        db.session.commit()
        flash('Parent inquiry link is ready to share.' if action == 'enable' else 'Parent inquiry link turned off. Saved inquiries were kept.', 'success')
        return redirect(url_for('ops.register', kind='queries', _anchor='parent-inquiry-link'), code=303)

    def resolve(token, *, lock=False):
        query = (db.session.query(PublicAdmissionLink, Institute)
                 .join(Institute, Institute.id == PublicAdmissionLink.institute_id)
                 .filter(PublicAdmissionLink.token == token, PublicAdmissionLink.enabled.is_(True), Institute.active.is_(True)))
        if lock:
            query = query.with_for_update()
        return query.populate_existing().first()

    def selections():
        settings = Settings.query.with_entities(Settings.category, Settings.value).filter(
            Settings.category.in_(('campus', 'class_name'))).all()
        catalog_campuses = {value for category, value in settings if category == 'campus' and value}
        catalog_classes = {value for category, value in settings if category == 'class_name' and value}
        flags = dict(db.session.query(setup['campus'].name, setup['campus'].active).all())
        campuses = sorted((catalog_campuses | {key for key, active in flags.items() if active})
                          - {key for key, active in flags.items() if not active}, key=str.casefold)
        maps = {}
        for campus, class_name, active in db.session.query(setup['mapping'].campus, setup['mapping'].class_name, setup['mapping'].active):
            maps.setdefault(campus, set())
            if active:
                maps[campus].add(class_name)
        return {campus: sorted(maps.get(campus, catalog_classes), key=str.casefold) for campus in campuses or ['']}

    def page(token, language, *, school_name='', groups=None, values=None, errors=None, saved=False, inactive=False, code=200):
        csrf = ''
        args = {'school_slug': school_link_name(school_name)} if school_name else {}
        own_url = url_for('public_admission.form', token=token, **args)
        if not inactive and not saved:
            if 'public_admission_seed' not in session:
                session['public_admission_seed'] = secrets.token_urlsafe(24)
            csrf = URLSafeTimedSerializer(app.secret_key, salt='parent-inquiry-csrf-v1').dumps(
                [token, session['public_admission_seed']])
        # Deliberately skip all private workspace context processors. The only
        # tenant content provided here is the school name and intake choices.
        body = app.jinja_env.get_template('public_admission.html').render(
            language=language, school_name=school_name, groups=groups or {}, values=values or {},
            errors=errors or {}, csrf=csrf, saved=saved, inactive=inactive, own_url=own_url,
            css_url=app.jinja_env.globals['url_for']('static', filename='public-admission.css'),
            mark_url=url_for('static', filename='instituteaxis-mark.svg'), choice_key=choice_key)
        return make_response(body, code)

    @public.after_request
    def privacy(response):
        response.headers.update({
            'Cache-Control': 'no-store',
            'Referrer-Policy': 'no-referrer',
            'X-Robots-Tag': 'noindex, nofollow',
            'Content-Security-Policy': "default-src 'none'; style-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        })
        return response

    def valid_form_token(token):
        seed = session.get('public_admission_seed')
        try:
            claims = URLSafeTimedSerializer(app.secret_key, salt='parent-inquiry-csrf-v1').loads(
                request.form.get('_form_token', ''), max_age=2 * 60 * 60)
            return bool(seed and claims == [token, seed])
        except BadData:
            return False

    def validate(groups):
        data, values, errors = {}, {}, {}
        for key, limit in (('name', 120), ('father', 120), ('phone', 32), ('referral', 120), ('notes', 500)):
            raw = request.form.get(key, '').strip()
            values[key] = raw[:limit]
            # Strip neither letters from names nor text from notes; reject
            # control characters except ordinary multiline whitespace.
            if (not raw and key not in ('notes', 'referral')) or len(raw) > limit or any(
                    unicodedata.category(v) in ('Cc', 'Cs') and v not in '\n\r\t' for v in raw):
                errors[key] = 'required' if not raw else 'invalid'
                continue
            data[key] = ' '.join(raw.split()) if key != 'notes' else raw
        if 'phone' in data:
            raw = data['phone']
            digits = ''.join(str(unicodedata.decimal(c)) for c in raw if c.isdecimal())
            international = raw.startswith(('+', '00'))
            if raw.startswith('00'):
                digits = digits[2:]
            if not re.fullmatch(r'\+?[\d ().-]+', raw) or not 10 <= len(digits) <= 15:
                errors['phone'] = 'invalid'
            else:
                # Treat local and international spellings of the same Pakistani
                # mobile as one number for retries. Save a human-readable form.
                if len(digits) == 11 and digits.startswith('03'):
                    digits = '92' + digits[1:]
                data['phone'] = '+' + digits if digits.startswith('92') or international else digits
        picked = request.form.get('selection', '')[:1000]
        values['selection'] = picked
        valid = {choice_key(campus, label): (campus, label)
                 for campus, classes in groups.items() for label in ['', *classes]}
        if picked not in valid:
            errors['selection'] = 'invalid'
        else:
            data['campus'], data['class_name'] = valid[picked]
        return data, values, errors

    def save_once(link, data):
        # Idempotent across processes, tabs, plus phone spacing/format changes.
        normalized_name = unicodedata.normalize('NFKC', data['name']).casefold()
        payload = json.dumps([link.institute_id, normalized_name, data['phone'], data['campus'], data['class_name']], ensure_ascii=False)
        key = app.secret_key
        if isinstance(key, str):
            key = key.encode()
        digest = hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()
        now = int(time.time())
        table = PublicAdmissionReceipt.__table__
        insert = postgres_insert if g.institute_engine.dialect.name == 'postgresql' else sqlite_insert
        statement = insert(table).values(digest=digest, expires=now+TWENTY_FOUR_HOURS)
        claimed = db.session.execute(statement.on_conflict_do_update(
            index_elements=['digest'], set_={'expires': now+TWENTY_FOUR_HOURS},
            where=table.c.expires <= now).returning(table.c.digest)).scalar_one_or_none()
        if claimed:
            row = Workflow(kind='queries', status='Active', data={
                **data, 'query_date': school_today().isoformat(),
                'source': 'Online parent form', 'online_parent_form': True, 'sms_consent': False,
                'online_inquiry_notice_at': now,
            })
            db.session.add(row)
            db.session.flush()
            db.session.add(Audit(action='Create online admission inquiry',
                                 data={'query_id': row.id, 'campus': data['campus']}))
        db.session.execute(delete(table).where(table.c.expires < now))
        db.session.commit()

    @public.route('/<token>', methods=['GET', 'POST'])
    @public.route('/<school_slug>/<token>', methods=['GET', 'POST'])
    def form(token, school_slug=None):
        language = 'ur' if request.args.get('lang') == 'ur' else 'en'
        if not LINK_RE.fullmatch(token):
            return page(token, language, inactive=True, code=404)
        resolved = resolve(token)
        if not resolved:
            return page(token, language, inactive=True, code=404)
        link, school = resolved
        g.institute_engine = identity['engine'](school.id)
        name = school_name(school)
        current_slug = school_link_name(name)
        has_receipt = session.get('public_admission_saved') == token and request.args.get('saved') == '1'
        if request.method == 'GET' and school_slug is not None and school_slug != current_slug:
            # Ignore the supplied label when routing to a school. A stale or
            # edited name can only lead to the actual token owner's current name.
            return redirect(url_for('public_admission.form', token=token, school_slug=current_slug,
                                    lang=language, saved=1 if has_receipt else None), code=302)

        if request.method == 'GET' and has_receipt:
            return page(token, language, school_name=name, saved=True)
        groups = selections()
        if request.method == 'GET':
            return page(token, language, school_name=name, groups=groups)

        request.max_content_length = 8192
        if not valid_form_token(token):
            return page(token, language, school_name=name, groups=groups, errors={'form': 'expired'}, code=400)
        if request.form.get('_website'):
            abort(400)
        data, values, errors = validate(groups)
        if errors:
            return page(token, language, school_name=name, groups=groups, values=values, errors=errors, code=422)
        if identity['limited'](f'public-admission:{school.id}', data['phone']):
            return page(token, language, school_name=name, groups=groups, values=values, errors={'form': 'limited'}, code=429)
        # The limiter commits its counter. Re-resolve and lock afterwards so a
        # just-disabled or replaced link can't accept a new PostgreSQL write.
        resolved = resolve(token, lock=True)
        if not resolved:
            return page(token, language, inactive=True, code=404)
        link, school = resolved
        fresh_groups = selections()
        data, values, errors = validate(fresh_groups)
        if errors:
            return page(token, language, school_name=name, groups=fresh_groups, values=values, errors=errors, code=422)
        save_once(link, data)
        session['public_admission_saved'] = token
        return redirect(url_for('public_admission.form', token=token, school_slug=current_slug, lang=language, saved=1), code=303)

    app.register_blueprint(public)
    app.register_blueprint(admin)
