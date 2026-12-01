"""Link a verified institute owner to the platform WhatsApp support number."""
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from datetime import datetime
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, session, url_for

from school_clock import SCHOOL_TIMEZONE
from whatsapp_reports import answer, prefers_urdu, select_report


PHONE = re.compile(r'[1-9][0-9]{7,14}')
CODE = re.compile(r'LINK ([A-Za-z0-9_-]{24})')
GUIDE_ACTOR = 'support:guide'
SERVICE_WINDOW = 24 * 60 * 60


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def configure_support_whatsapp(app, db):
    public = Blueprint('support_whatsapp', __name__, url_prefix='/webhooks/support')
    models = app.extensions['support_models']
    Ticket, Reply = models['ticket'], models['reply']
    identity = app.extensions['identity_models']
    bind = app.extensions.get('identity_bind_key')
    control = {'info': {'identity_control': True}}
    lock = app.extensions['vendor_helpers']['lock']

    class Link(db.Model):
        __bind_key__ = bind
        __tablename__ = 'support_whatsapp_link'
        __table_args__ = control
        owner_id = db.Column(db.Integer, primary_key=True)
        owner_version = db.Column(db.Integer, nullable=False)
        phone = db.Column(db.String(15), unique=True)
        verification = db.Column(db.String(64), unique=True)
        expires = db.Column(db.Float, nullable=False, default=0)
        connection = db.Column(db.String(24))
        ticket_id = db.Column(db.String(43))
        connected_at = db.Column(db.Float, nullable=False, default=0)
        last_message = db.Column(db.Float, nullable=False, default=0)

    class Thread(db.Model):
        __bind_key__ = bind
        __tablename__ = 'support_whatsapp_thread'
        __table_args__ = control
        ticket_id = db.Column(db.String(43), primary_key=True)
        owner_id = db.Column(db.Integer, nullable=False)
        connection = db.Column(db.String(24), nullable=False)

    class ReportConsent(db.Model):
        __bind_key__ = bind
        __tablename__ = 'support_whatsapp_report_consent'
        __table_args__ = control
        owner_id = db.Column(db.Integer, primary_key=True)
        connection = db.Column(db.String(24), nullable=False)

    class ReportRequest(db.Model):
        __bind_key__ = bind
        __tablename__ = 'support_whatsapp_report_request'
        __table_args__ = control
        nonce = db.Column(db.String(64), primary_key=True)
        owner_id = db.Column(db.Integer, nullable=False, index=True)
        created = db.Column(db.Float, nullable=False)

    def report_enabled(row):
        if not row:
            return False
        consent = db.session.get(ReportConsent, row.owner_id)
        return bool(consent and consent.connection == row.connection)

    def settings():
        names = ('APP_SECRET', 'VERIFY_TOKEN', 'PHONE_NUMBER_ID', 'NUMBER', 'ACCESS_TOKEN', 'GRAPH_VERSION')
        values = {name: app.config.get('SUPPORT_WHATSAPP_' + name, os.getenv('SUPPORT_WHATSAPP_' + name, '')) for name in names}
        if (not all(values.values()) or not PHONE.fullmatch(values['NUMBER'])
                or not re.fullmatch(r'[0-9]{5,32}', values['PHONE_NUMBER_ID'])
                or not re.fullmatch(r'v[0-9]{1,3}\.0', values['GRAPH_VERSION'])):
            return None
        return values

    def active_school(link):
        owner = db.session.get(identity['owner'], link.owner_id)
        if owner and owner.active and owner.version == link.owner_version:
            school = db.session.get(identity['institute'], owner.institute_id)
            if school and school.active:
                return school
        return None

    def valid_link(owner_id):
        row = db.session.get(Link, owner_id)
        if row and row.phone and active_school(row):
            return row
        return None

    def owner_state(actor):
        cfg = settings()
        if actor['role'] != 'Owner' or not cfg:
            return None
        row = valid_link(session['owner_id'])
        return {'phone_suffix': row.phone[-4:] if row else '',
                'link_url': url_for('support.whatsapp_link'), 'reports_enabled': report_enabled(row)}

    def owner_action(actor):
        cfg = settings()
        if actor['role'] != 'Owner':
            abort(403)
        if not cfg:
            abort(404)
        owner_id = session['owner_id']
        row = db.session.get(Link, owner_id)
        action = request.form.get('action')
        if action in ('reports-enable', 'reports-disable'):
            if not valid_link(owner_id):
                abort(409)
            consent = db.session.get(ReportConsent, owner_id)
            if action == 'reports-enable':
                if consent:
                    consent.connection = row.connection
                else:
                    db.session.add(ReportConsent(owner_id=owner_id, connection=row.connection))
            elif consent:
                db.session.delete(consent)
            db.session.commit()
            flash('WhatsApp report setting saved.', 'success')
            return redirect(url_for('support.inbox'))
        if action == 'disconnect':
            consent = db.session.get(ReportConsent, owner_id)
            if consent:
                db.session.delete(consent)
            if row:
                db.session.delete(row)
            db.session.commit()
            flash('WhatsApp disconnected. Existing tickets remain available.', 'success')
            return redirect(url_for('support.inbox'))
        if action != 'link':
            abort(422)
        if valid_link(owner_id):
            abort(409)
        if not row:
            row = Link(owner_id=owner_id, owner_version=session['owner_version'])
            db.session.add(row)
        code = secrets.token_urlsafe(18)
        row.owner_version = session['owner_version']
        row.phone = None
        row.connection = None
        row.ticket_id = None
        row.connected_at = 0
        row.last_message = 0
        row.verification = digest(code)
        row.expires = time.time() + 10 * 60
        db.session.commit()
        instruction = 'LINK ' + code
        whatsapp_url = 'https://wa.me/' + cfg['NUMBER'] + '?' + urlencode({'text': instruction})
        return render_template('support_whatsapp_link.html', title='Connect WhatsApp',
                               link_code=instruction, whatsapp_url=whatsapp_url)

    def send_message(cfg, phone, body=None):
        # Support notifications carry no ticket contents. Report replies only
        # contain approved aggregates or a normal authenticated report link.
        if body is None:
            body = 'An InstituteAxis Support reply is ready. Open Support on the web or in the Owner App to read it.'
        payload = {'messaging_product': 'whatsapp', 'to': phone, 'type': 'text',
                   'text': {'body': body, 'preview_url': False}}
        url = 'https://graph.facebook.com/' + cfg['GRAPH_VERSION'] + '/' + cfg['PHONE_NUMBER_ID'] + '/messages'
        req = Request(url, data=json.dumps(payload).encode(), method='POST',
                      headers={'Authorization': 'Bearer ' + cfg['ACCESS_TOKEN'], 'Content-Type': 'application/json'})
        try:
            with urlopen(req, timeout=6) as response:
                response.read(1024)
        except (URLError, OSError):
            # The in-app reply is already saved. Do not retry a possibly delivered message.
            app.logger.warning('Could not confirm a WhatsApp delivery.')

    def notify_human(ticket_id):
        cfg = settings()
        source = db.session.get(Thread, ticket_id) if cfg else None
        if not source:
            return
        row = valid_link(source.owner_id)
        if row and row.connection == source.connection and time.time() - row.last_message < SERVICE_WINDOW:
            send_message(cfg, row.phone)

    def requested_report(row, school, nonce, body, choice, received, now):
        recent = ReportRequest.query.filter_by(owner_id=row.owner_id)
        recent.filter(ReportRequest.created < now-2*SERVICE_WINDOW).delete(synchronize_session=False)
        if recent.filter(ReportRequest.created > now-3600).count() >= 30:
            return None
        enabled = report_enabled(row)
        day = datetime.fromtimestamp(received, SCHOOL_TIMEZONE).date()
        if enabled:
            message = answer(app, school.id, body, choice, day)
        elif prefers_urdu(body):
            message = 'واٹس ایپ پر رپورٹ وصول کرنے کے لیے اپنے مالک اکاؤنٹ میں مدد والا صفحہ کھولیں اور وہاں واٹس ایپ رپورٹیں فعال کریں۔'
        else:
            message = 'To receive reports on this number, sign in to the owner account and enable WhatsApp reports in Support.'
        db.session.add(ReportRequest(nonce=nonce, owner_id=row.owner_id, created=now))
        return row.phone, message, row.connection, enabled

    def record_message(message):
        if not isinstance(message, dict) or message.get('type') != 'text':
            return None
        phone, message_id = message.get('from'), message.get('id')
        body = message.get('text')
        body = body.get('body') if isinstance(body, dict) else None
        if (not isinstance(phone, str) or not PHONE.fullmatch(phone)
                or not isinstance(message_id, str) or not 1 <= len(message_id) <= 512
                or not isinstance(body, str) or not 1 <= len(body.strip()) <= 10000):
            return None
        body = body.strip()
        try:
            received = int(message.get('timestamp', ''))
        except (TypeError, ValueError, OverflowError):
            return None
        now = time.time()
        if not now - SERVICE_WINDOW < received <= now + 60:
            return None
        match = CODE.fullmatch(body)
        if match:
            row = Link.query.filter_by(verification=digest(match[1])).first()
            if (row and row.expires > now and active_school(row)
                    and not Link.query.filter_by(phone=phone).first()):
                row.phone = phone
                row.connection = secrets.token_urlsafe(18)
                row.connected_at = min(received, now)
                row.last_message = row.connected_at
                row.verification = None
                row.expires = 0
            return None
        if body.startswith('LINK '):
            return None
        row = Link.query.filter_by(phone=phone).first()
        school = active_school(row) if row else None
        if not school or received < row.connected_at:
            return None
        nonce = digest('whatsapp-inbound:' + message_id)
        if db.session.get(ReportRequest,nonce) or Reply.query.filter_by(nonce=nonce).first():
            return None
        choice = select_report(body)
        if choice:
            row.last_message = max(row.last_message, min(received, now))
            return requested_report(row, school, nonce, body, choice, received, now)
        actor = 'owner:' + str(row.owner_id)
        ticket = db.session.get(Ticket, row.ticket_id) if row.ticket_id else None
        new = not ticket or ticket.status == 'Resolved'
        if new:
            if Ticket.query.filter_by(school_id=school.id, actor=actor).filter(Ticket.created > now - SERVICE_WINDOW).count() >= 10:
                return None
            ticket = Ticket(id=secrets.token_urlsafe(32), school_id=school.id, school_code=school.code,
                            actor=actor, label='School owner · WhatsApp', campus='', subject='WhatsApp support request',
                            category='Technical', priority='Normal', nonce=digest(nonce + ':ticket'), fingerprint=digest(body))
            db.session.add(ticket)
            db.session.add(Thread(ticket_id=ticket.id, owner_id=row.owner_id, connection=row.connection))
            row.ticket_id = ticket.id
            db.session.flush()
        elif Reply.query.filter_by(ticket_id=ticket.id, sender=actor).filter(Reply.created > now - 3600).count() >= 50:
            return None
        ticket.updated = now
        ticket.status = 'Open'
        row.last_message = max(row.last_message, min(received, now))
        db.session.add(Reply(ticket_id=ticket.id, sender=actor, label='School owner · WhatsApp',
                             body=body, nonce=nonce, fingerprint=digest(body)))
        if new:
            guide = app.extensions['assistant_helpers']['support_answer'](body)
            if guide:
                ticket.status = 'Waiting for School'
                db.session.add(Reply(ticket_id=ticket.id, sender=GUIDE_ACTOR, label='InstituteAxis Guide',
                                     body=guide, nonce=digest(nonce + ':guide'), fingerprint=digest(guide)))
                return phone, None, row.connection, False
        return None

    @public.route('/whatsapp', methods=['GET', 'POST'])
    def webhook():
        cfg = settings()
        if not cfg:
            abort(404)
        if request.method == 'GET':
            token = request.args.get('hub.verify_token', '')
            challenge = request.args.get('hub.challenge', '')
            if (request.args.get('hub.mode') != 'subscribe'
                    or not hmac.compare_digest(token.encode(), cfg['VERIFY_TOKEN'].encode())
                    or not re.fullmatch(r'[0-9]{1,100}', challenge)):
                abort(403)
            return Response(challenge, mimetype='text/plain')
        if request.content_length is not None and request.content_length > 1024 * 1024:
            abort(413)
        raw = request.stream.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            abort(413)
        expected = 'sha256=' + hmac.new(cfg['APP_SECRET'].encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(request.headers.get('X-Hub-Signature-256', '').encode(), expected.encode()):
            abort(403)
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            abort(400)
        if not isinstance(data, dict) or data.get('object') != 'whatsapp_business_account':
            return '', 200
        messages = []
        for entry in dict_items(data.get('entry')):
            for change in dict_items(entry.get('changes')):
                value = change.get('value')
                if change.get('field') != 'messages' or not isinstance(value, dict):
                    continue
                metadata = value.get('metadata')
                if isinstance(metadata, dict) and metadata.get('phone_number_id') == cfg['PHONE_NUMBER_ID']:
                    messages.extend(dict_items(value.get('messages')))
        if not messages:
            return '', 200
        lock()
        outgoing = [result for message in messages if (result := record_message(message))]
        db.session.commit()
        for phone, body, connection, needs_consent in dict.fromkeys(outgoing):
            row = Link.query.filter_by(phone=phone, connection=connection).first()
            if row and active_school(row) and (not needs_consent or report_enabled(row)):
                send_message(cfg, phone, body)
        return '', 200

    app.register_blueprint(public)
    app.extensions['support_whatsapp'] = {'state': owner_state, 'action': owner_action, 'notify': notify_human}


def dict_items(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []
