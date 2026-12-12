"""Retire a school's workspace and provision a fresh identity for reassignment."""
import re
import secrets
import time
from threading import Lock, Thread

from sqlalchemy import delete, select, text
from sqlalchemy.schema import DropSchema
from werkzeug.security import check_password_hash

from school_apps import FACE_UPLOAD_TTL
from school_face_storage import configured_storage


def configure_school_reset(app, db):
    helpers = app.extensions['identity_helpers']
    School = app.extensions['identity_models']['institute']
    Owner = app.extensions['identity_models']['owner']
    bind = app.extensions['identity_bind_key']

    class Cleanup(db.Model):
        __bind_key__ = bind
        __tablename__ = 'vendor_school_reset_cleanup'
        __table_args__ = {'info': {'identity_control': True}}
        storage_key = db.Column(db.String(32), primary_key=True)
        sqlite_pending = db.Column(db.Boolean, nullable=False)
        face_build_ids = db.Column(db.JSON, nullable=False)
        next_attempt = db.Column(db.Float, nullable=False)

    def queue_cleanup(school, builds, sqlite_pending):
        face_builds = [build for build in builds if build.attempts and
                       (build.spec or {}).get('face_storage')]
        if not sqlite_pending and not face_builds:
            return False
        # Upload URLs already issued to the retired builder can still be used
        # until their signature expires. No new URLs can be issued after reset.
        now = time.time()
        last_upload = max((build.finished or now for build in face_builds), default=0)
        db.session.add(Cleanup(storage_key=school.storage_key, sqlite_pending=sqlite_pending,
                               face_build_ids=[build.id for build in face_builds],
                               next_attempt=max(now, last_upload + FACE_UPLOAD_TTL)))
        return True

    def remove_face_builds(build_ids):
        client, bucket = configured_storage() or (None, None)
        if client is None:
            raise RuntimeError('Face Attendance storage is unavailable.')
        for build_id in build_ids:
            if not re.fullmatch(r'[A-Za-z0-9_-]{43}', build_id):
                raise ValueError('Invalid Face Attendance build identifier.')
            prefix = f'face/{build_id}/'
            paginator = client.get_paginator('list_objects_v2')
            for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
                keys = [{'Key': item['Key']} for item in page.get('Contents', [])
                        if item['Key'].startswith(prefix)]
                if keys and client.delete_objects(Bucket=bucket, Delete={'Objects': keys}).get('Errors'):
                    raise RuntimeError('Face Attendance storage could not remove all files.')

    def clean_due_storage(storage_key=None):
        while True:
            ready = Cleanup.query.filter(Cleanup.next_attempt <= time.time())
            if storage_key is not None:
                ready = ready.filter_by(storage_key=storage_key)
            row = ready.order_by(Cleanup.next_attempt).with_for_update(skip_locked=True).first()
            if row is None:
                db.session.rollback()
                return
            try:
                if row.sqlite_pending:
                    helpers['remove_sqlite_workspace'](row.storage_key)
                    row.sqlite_pending = False
                if row.face_build_ids:
                    remove_face_builds(row.face_build_ids)
            except Exception:
                row.next_attempt = time.time() + 300
                app.logger.warning('Retired school storage cleanup will retry.')
            else:
                db.session.delete(row)
            db.session.commit()

    cleanup_lock = Lock()

    def start_cleanup():
        if not cleanup_lock.acquire(blocking=False):
            return

        def worker():
            while True:
                with app.app_context():
                    try:
                        clean_due_storage()
                    except Exception:
                        db.session.rollback()
                        app.logger.warning('Could not check the retired school storage queue.')
                time.sleep(60)

        Thread(target=worker, name='school-reset-cleanup', daemon=True).start()

    def reset(school, code, name, email, password, audit):
        """Caller holds the vendor lock. Commit the cutover with its audit."""
        if code.strip().upper() == school.code:
            raise ValueError('Enter a different Institute Code for the new school.')
        app.extensions['school_app_helpers']['lock']()
        connection = db.session.connection(bind_arguments={'mapper': School})
        postgres = connection.dialect.name == 'postgresql'
        if postgres:
            connection.execute(text("SET LOCAL lock_timeout = '5s'"))
            if not connection.scalar(text('SELECT pg_try_advisory_xact_lock(715932801)')):
                raise ValueError('Firebase registration is in progress. Try the reset again shortly.')

        owners = Owner.query.filter_by(institute_id=school.id)
        if any(check_password_hash(owner.password_hash, password) for owner in owners):
            raise ValueError('Use a password different from the previous school owner password.')

        # Provision before retiring the old identity. The new school gets new
        # database, account, app signing and Android package identities.
        new_storage_key = secrets.token_hex(16)
        try:
            replacement = helpers['provision'](code, name, email, password, commit=False,
                                               storage_key=new_storage_key)
            builds = app.extensions['school_app_models']['build'].query.filter_by(school_key=school.storage_key).all()
            pending = queue_cleanup(school, builds, sqlite_pending=not postgres)
            erase_control_rows(connection, school, owners.with_entities(Owner.id).statement)
            if postgres:
                if not re.fullmatch(r'[0-9a-f]{32}', school.storage_key):
                    raise ValueError('Invalid institute storage identity.')
                connection.execute(DropSchema('school_' + school.storage_key, cascade=True, if_exists=True))
            db.session.delete(school)
            db.session.add(audit)
            db.session.commit()
            return replacement, pending
        except Exception:
            db.session.rollback()
            if not postgres:
                try:
                    helpers['remove_sqlite_workspace'](new_storage_key)
                except OSError:
                    app.logger.warning('Could not remove incomplete test workspace storage.')
            raise

    def erase_control_rows(connection, school, owner_ids):
        tables = db.metadatas[bind].tables
        ticket = tables['support_ticket']
        reply = tables['support_reply']
        tickets = select(ticket.c.id).where(ticket.c.school_id == school.id)
        replies = select(reply.c.id).where(reply.c.ticket_id.in_(tickets))
        invoice = tables['client_invoice']
        invoices = select(invoice.c.id).where(invoice.c.institute_id == school.id)
        build = tables['school_app_build']
        builds = select(build.c.id).where(build.c.school_key == school.storage_key)

        def erase(table_name, key, value, *, multiple=False):
            table = tables[table_name]
            column = table.c[key]
            connection.execute(delete(table).where(column.in_(value) if multiple else column == value))

        for name in ('support_whatsapp_report_request', 'support_whatsapp_report_consent',
                     'support_whatsapp_thread', 'support_whatsapp_link'):
            erase(name, 'owner_id', owner_ids, multiple=True)
        erase('support_file', 'reply_id', replies, multiple=True)
        erase('support_reply', 'ticket_id', tickets, multiple=True)
        erase('support_ticket', 'school_id', school.id)
        erase('client_payment', 'invoice_id', invoices, multiple=True)
        for name in ('client_invoice', 'client_service', 'public_admission_link', 'identity_owner'):
            erase(name, 'institute_id', school.id)
        erase('school_app_artifact', 'build_id', builds, multiple=True)
        erase('school_app_build', 'school_key', school.storage_key)
        erase('school_app_signing', 'school_key', school.storage_key)
        # Keep the retired Firebase project ID reserved so an old environment
        # assignment cannot attach that project's clients to another school.
        firebase = tables['firebase_school_assignment']
        connection.execute(firebase.update().where(firebase.c.school_key == school.storage_key)
                           .values(state='retired', configs={}, updated=time.time()))

    app.extensions['school_reset_cleanup_start'] = start_cleanup
    return reset, clean_due_storage
