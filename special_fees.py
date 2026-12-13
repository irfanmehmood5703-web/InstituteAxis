"""One-off notices and reprintable receipts backed by the normal fee objects."""
from collections import defaultdict
from datetime import date
import hashlib
import hmac
import json
import re
import secrets

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.exceptions import NotFound

from operations import money
from receipt_particulars import saved_allocation
from school_clock import school_today

BATCH_LIMIT = 200
NOTICE_PRINT_PREVIEW_SIZE = 500
APPLY_LIMIT = 1000
PREVIEW_TTL = 15 * 60
MAX_HEADS = 6
MAX_INTEGER_PAISA = 2_147_483_647
SPECIAL_ONLY = 'special-only:'
OPENING_DUES_ONLY = SPECIAL_ONLY + 'opening-dues:'


def is_special_only(bill):
    return (bill.source or '').startswith(SPECIAL_ONLY)


def normal_bill_filter(Bill):
    # Legacy/imported bills can have a NULL source and remain regular bills.
    return or_(Bill.source.is_(None), ~Bill.source.startswith(SPECIAL_ONLY))


def merge_monthly(bill, lines, source, due):
    if bill.frozen:
        raise ValueError('Unfreeze the special-only challan before adding regular monthly fees.')
    if bill.total + sum(x['amount'] for x in lines) > MAX_INTEGER_PAISA:
        raise ValueError('Regular and special fees together exceed the challan limit.')
    # Do not reorder any paid fee head. Old receipts keep their original indices.
    bill.lines = [*bill.lines, *(dict(line, merged_monthly_head=True) for line in lines)]
    bill.source = source
    bill.due = due


def configure_special_fees(app, db, Student):
    bp = Blueprint('special_fees', __name__, url_prefix='/workspace/special-fees')
    ops = app.extensions['ops_models']
    Bill, Receipt, Audit = (ops[key] for key in ('bill', 'receipt', 'audit'))
    Details = app.extensions['record_models']['student']

    class SpecialFeeCampaign(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        token = db.Column(db.String(43), nullable=False, unique=True)
        fingerprint = db.Column(db.String(64), nullable=False)
        title = db.Column(db.String(120), nullable=False)
        message = db.Column(db.Text, nullable=False)
        month = db.Column(db.String(7), nullable=False, index=True)
        due = db.Column(db.Date, nullable=False)
        created = db.Column(db.Date, nullable=False)
        parent_notice = db.Column(db.Boolean, nullable=False)
        heads = db.Column(db.JSON, nullable=False)

    class SpecialFeeGeneralNotice(db.Model):
        # Additive table; existing vouchers need no data or column migration.
        campaign_id = db.Column(db.Integer, db.ForeignKey('special_fee_campaign.id'), primary_key=True)
        campus = db.Column(db.String(160), nullable=False, index=True)  # blank means institute-wide ownership
        campaign = db.relationship(SpecialFeeCampaign)

    class SpecialFeeCharge(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        campaign_id = db.Column(db.Integer, db.ForeignKey('special_fee_campaign.id'), nullable=False, index=True)
        student_id = db.Column(db.Integer, db.ForeignKey('student.id'), nullable=False, index=True)
        bill_id = db.Column(db.Integer, db.ForeignKey('bill.id'), nullable=True, index=True)
        receipt_floor = db.Column(db.Integer, nullable=False, default=0)
        cancelled = db.Column(db.Boolean, nullable=False, default=False)
        campaign = db.relationship(SpecialFeeCampaign)
        __table_args__ = (db.UniqueConstraint('campaign_id', 'student_id'),)

    class Access:
        def campuses(self, *permissions):
            helpers = app.extensions['staff_access_helpers']
            principal = getattr(g, 'staff_principal', None)
            allowed = set(helpers['campuses']())
            if principal is not None:
                for permission in permissions:
                    allowed &= helpers['grant'](principal, permission)
            return sorted(allowed)

        def has(self, permission, campus):
            principal = getattr(g, 'staff_principal', None)
            if principal is None:
                return True
            return campus in app.extensions['staff_access_helpers']['grant'](principal, permission)

        def require(self, permission, campus):
            if not self.has(permission, campus):
                abort(403, 'This campus is not granted for the selected fee action.')

    access = Access()

    def campus(student_id):
        d = Details.query.filter_by(student_id=student_id).first()
        return (d.data or {}).get('campus', '') if d else ''

    def scoped_charges():
        # The student join applies existing campus restrictions; the DB session
        # is separately scoped to the signed-in institute.
        return SpecialFeeCharge.query.join(Student, Student.id == SpecialFeeCharge.student_id)

    def pending(student_ids, month):
        if not student_ids:
            return []
        return (scoped_charges().join(SpecialFeeCampaign)
                .filter(SpecialFeeCharge.student_id.in_(student_ids), SpecialFeeCharge.bill_id.is_(None),
                        SpecialFeeCharge.cancelled.is_(False), SpecialFeeCampaign.month == month)
                .order_by(SpecialFeeCharge.id).all())

    def chunks(values):
        for offset in range(0, len(values), 500):
            yield values[offset:offset + 500]

    def bill_rows(student_ids, month, *, lock=False):
        rows = []
        for batch in chunks(student_ids):
            q = Bill.query.filter(Bill.student_id.in_(batch), Bill.month == month).order_by(Bill.id)
            rows.extend((q.with_for_update().populate_existing() if lock else q).all())
        return rows

    def receipt_floors(bills):
        floors = {}
        for batch in chunks([bill.id for bill in bills]):
            floors.update(db.session.query(Receipt.bill_id, db.func.max(Receipt.id))
                          .filter(Receipt.bill_id.in_(batch)).group_by(Receipt.bill_id).all())
        return floors

    def attach(bill, charges, *, receipt_floor=None):
        if not charges:
            return
        if bill.frozen:
            raise ValueError('Unfreeze the challan before adding a special fee.')
        new_bill = bill.id is None
        if new_bill:
            db.session.flush()
        known = {x.get('special_fee_charge_id') for x in bill.lines}
        lines = list(bill.lines)
        if receipt_floor is None:
            receipt_floor = 0 if new_bill else (db.session.query(db.func.max(Receipt.id)).filter_by(bill_id=bill.id).scalar() or 0)
        for charge in charges:
            if charge.cancelled or charge.student_id != bill.student_id or charge.campaign.month != bill.month:
                raise ValueError('The fee notice and challan no longer match. Review the selection.')
            if charge.bill_id is not None or charge.id in known:
                if charge.bill_id == bill.id and charge.id in known:
                    continue
                raise ValueError('This special fee is already linked to a challan.')
            lines.extend(dict(particular=x['label'], display_name=x['label'], amount=x['amount'],
                              kind='special_fee', special_fee_charge_id=charge.id)
                         for x in charge.campaign.heads)
            charge.bill_id = bill.id
            charge.receipt_floor = receipt_floor
        if sum(x['amount'] for x in lines) > MAX_INTEGER_PAISA:
            raise ValueError('The combined fee exceeds the supported challan amount.')
        bill.lines = lines

    def amount(campaign):
        return sum(x['amount'] for x in campaign.heads)

    def register_authorized():
        return session.get('owner_id') or getattr(g, 'staff_principal', None) is not None or app.testing

    @bp.before_request
    def protect():
        if not register_authorized():
            abort(403)
        if request.method == 'POST':
            token = request.form.get('_csrf', '')
            if not token or not hmac.compare_digest(token, session.get('record_csrf', '')):
                abort(400, 'Reload this page before submitting.')
            if request.endpoint != 'special_fees.print_batch':
                app.extensions['admission_capacity']['lock']()

    @bp.errorhandler(ValueError)
    def invalid(exc):
        db.session.rollback()
        return render_template('operation_error.html', title='Check the special fee', error=str(exc)), 422

    @bp.errorhandler(IntegrityError)
    @bp.errorhandler(StaleDataError)
    def concurrent(_):
        db.session.rollback()
        return render_template('operation_error.html', title='Special fee not saved',
                               error='The selection changed. Reload and review before trying again.'), 409

    def ids(key):
        raw = request.form.getlist(key)
        if not 1 <= len(raw) <= BATCH_LIMIT or any(not re.fullmatch(r'[1-9][0-9]{0,9}', v) for v in raw):
            raise ValueError(f'Select between 1 and {BATCH_LIMIT} records.')
        return list(dict.fromkeys(int(v) for v in raw))

    def text_field(raw, limit, label, *, multiline=False):
        value = raw.strip()
        if len(value) > limit or any((ord(c) < 32 and c not in ('\n\r\t' if multiline else '')) or ord(c) == 127 for c in value):
            raise ValueError(f'Enter a valid {label} of up to {limit} characters.')
        return value

    def load_student_selection(selected):
        students = Student.query.filter(Student.id.in_(selected), Student.status == 'Active').all()
        if len(students) != len(selected):
            raise ValueError('Choose active students from the permitted campus.')
        return {s.id: s for s in students}

    def notice_text(*, general=False):
        form = request.form
        title = text_field(form.get('title', ''), 120, 'title')
        message = text_field(form.get('message', ''), 1200, 'notice', multiline=True)
        if not title:
            raise ValueError('Enter a notice title.' if general else 'Enter a voucher title.')
        if general and len(message.splitlines()) > 12:
            raise ValueError('Use no more than 12 lines for the printable notice.')
        return dict(title=title, message=message)

    def notice_billing(*, previous=None):
        form = request.form
        today = school_today()
        try:
            month = form.get('month', '')
            if not re.fullmatch(r'[0-9]{4}-[0-9]{2}', month):
                raise ValueError()
            if not (previous and month == previous.month) and not today.strftime('%Y-%m') <= month <= f'{today.year + 2}-12':
                raise ValueError()
            date.fromisoformat(month + '-01')
            due = date.fromisoformat(form.get('due', ''))
            if due < today and not (previous and due == previous.due):
                raise ValueError()
        except ValueError:
            raise ValueError('Select a current or future challan month and a valid due date.') from None
        labels, amounts = form.getlist('head'), form.getlist('amount')
        if len(labels) != len(amounts) or not 1 <= len(labels) <= MAX_HEADS:
            raise ValueError(f'Enter up to {MAX_HEADS} fee heads.')
        heads = []
        for label, raw in zip(labels, amounts):
            if not label.strip() and not raw.strip():
                continue
            label = text_field(label, 120, 'fee head')
            if not label or not re.fullmatch(r'[0-9]{1,8}(?:\.[0-9]{1,2})?', raw.strip()):
                raise ValueError('Enter a fee head and a positive amount with no more than two decimal places.')
            value = money(raw)
            if not value or value > MAX_INTEGER_PAISA:
                raise ValueError('Enter a positive fee amount within the challan limit.')
            heads.append(dict(label=label, amount=value))
        if not heads or len({x['label'].casefold() for x in heads}) != len(heads):
            raise ValueError('Enter at least one fee head without duplicate names.')
        if sum(x['amount'] for x in heads) > MAX_INTEGER_PAISA:
            raise ValueError('The voucher exceeds the supported challan amount.')
        return dict(month=month, due=due, heads=heads)

    def validate_create(*, general=False, bound_campus=''):
        form = request.form
        token = form.get('token', '')
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
            raise ValueError('Reload the form before saving another voucher.')
        selected = [] if general else ids('student_ids')
        parent_notice = not general and form.get('parent_notice') == 'yes'
        append_existing = not general and form.get('append_existing') == 'yes'
        data = dict(**notice_text(general=general), **notice_billing(), parent_notice=parent_notice)
        payload = [data, sorted(selected), append_existing]
        if general:
            payload.extend(['general-notice', bound_campus])
        fingerprint = digest(payload)
        return token, fingerprint, data, selected, append_existing

    def digest(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()

    def visible_notices(permission='fees.view'):
        q = SpecialFeeGeneralNotice.query
        if getattr(g, 'staff_principal', None) is not None:
            q = q.filter(SpecialFeeGeneralNotice.campus.in_(access.campuses('fees.view', permission)))
        return q

    def notice_index(today):
        notices = visible_notices()
        campaigns = (notices.join(SpecialFeeCampaign)
                     .order_by(SpecialFeeGeneralNotice.campaign_id.desc()).limit(50).all())
        staff = getattr(g, 'staff_principal', None) is not None
        create_campuses = access.campuses('fees.view', 'fees.create')
        return render_template('special_fee_notice_index.html', title='Special Fee Vouchers', notices=campaigns,
                               staff=staff, create_campuses=create_campuses, edit_campuses=access.campuses('fees.view', 'fees.update'),
                               token=secrets.token_urlsafe(32),
                               month=today.strftime('%Y-%m'), due=today.isoformat(), head_limit=MAX_HEADS)

    @bp.get('')
    def index():
        today = school_today()
        if request.args.get('mode') == 'notice':
            return notice_index(today)
        filters = app.extensions['record_helpers']
        candidates = filters['filter_students']().filter(Student.status == 'Active').order_by(Student.name, Student.id).limit(BATCH_LIMIT + 1).all()
        charges = scoped_charges().with_entities(SpecialFeeCharge.campaign_id,
                                                 db.func.count(SpecialFeeCharge.id).label('student_count')).group_by(SpecialFeeCharge.campaign_id).subquery()
        campaigns = (db.session.query(SpecialFeeCampaign, charges.c.student_count)
                     .join(charges, charges.c.campaign_id == SpecialFeeCampaign.id)
                     .outerjoin(SpecialFeeGeneralNotice)
                     .filter(SpecialFeeGeneralNotice.campaign_id.is_(None))
                     .order_by(SpecialFeeCampaign.id.desc()).limit(50).all())
        rows = candidates[:BATCH_LIMIT]
        campuses = filters['raw_many']('student', rows)
        return render_template('special_fees.html', title='Special Fee Vouchers', rows=rows,
                               campaigns=campaigns, over_limit=len(candidates) > BATCH_LIMIT,
                               campuses=campuses, choices=filters['choices'](),
                               token=secrets.token_urlsafe(32), month=today.strftime('%Y-%m'),
                               due=today.isoformat(), head_limit=MAX_HEADS)

    def save_notice():
        bound_campus = request.form.get('notice_campus', '')
        if bound_campus and bound_campus not in access.campuses('fees.view', 'fees.create'):
            abort(403, 'Choose a campus you can view and create fees for.')
        if not bound_campus and getattr(g, 'staff_principal', None) is not None:
            abort(403, 'Only the owner can save an institute-wide notice.')
        token, fingerprint, data, _, _ = validate_create(general=True, bound_campus=bound_campus)
        prior = SpecialFeeCampaign.query.filter_by(token=token).first()
        if prior:
            if not hmac.compare_digest(prior.fingerprint, fingerprint):
                abort(409, 'This form has already been used for a different voucher.')
            return redirect(url_for('special_fees.detail', cid=prior.id), code=303)
        campaign = SpecialFeeCampaign(token=token, fingerprint=fingerprint, created=school_today(), **data)
        notice = SpecialFeeGeneralNotice(campaign=campaign, campus=bound_campus)
        db.session.add(notice)
        db.session.flush()
        db.session.add(Audit(action='Save printable general payment notice', data=dict(
            campaign_id=campaign.id, campus=bound_campus, month=campaign.month, amount=amount(campaign))))
        db.session.commit()
        flash('General notice saved. No student was charged and nothing was sent.', 'success')
        return redirect(url_for('special_fees.detail', cid=campaign.id), code=303)

    def notice_content(campaign):
        return dict(title=campaign.title, message=campaign.message, month=campaign.month,
                    due=campaign.due, heads=campaign.heads)

    def notice_has_charges(notice):
        # Financial fields stay locked after the first assignment, even if the
        # pupil moves campuses or the charge is queued or cancelled. The
        # tenant-bound query returns only a boolean for an editable notice.
        charge = SpecialFeeCharge.__table__
        stmt = charge.select().with_only_columns(charge.c.id).where(
            charge.c.campaign_id == notice.campaign_id).limit(1)
        conn = db.session.connection(bind_arguments={'mapper': SpecialFeeCharge.__mapper__})
        return conn.execute(stmt).scalar() is not None

    @bp.route('/<int:cid>/edit', methods=['GET', 'POST'])
    def edit_notice(cid):
        notice = visible_notices('fees.update').filter_by(campaign_id=cid).first_or_404()
        campaign = notice.campaign
        locked = notice_has_charges(notice)
        before = notice_content(campaign)
        version = digest([cid, before, locked])
        today = school_today()
        current_month = today.strftime('%Y-%m')

        def show(error=None, *, draft=False, status=200):
            form = request.form
            values = dict(title=campaign.title, message=campaign.message,
                          month=campaign.month, due=campaign.due.isoformat(),
                          labels=[head['label'] for head in campaign.heads],
                          amounts=[str(head['amount'] // 100) + f".{head['amount'] % 100:02d}"
                                   for head in campaign.heads])
            if draft:
                values.update(title=form.get('title', ''), message=form.get('message', ''))
                if not locked:
                    values.update(month=form.get('month', ''), due=form.get('due', ''),
                                  labels=form.getlist('head')[:MAX_HEADS], amounts=form.getlist('amount')[:MAX_HEADS])
            page = render_template('special_fee_notice_edit.html', title='Edit general notice', notice=notice,
                                   campaign=campaign, locked=locked, version=version, error=error, form_values=values,
                                   head_limit=MAX_HEADS, month_min=current_month if campaign.month >= current_month else '',
                                   due_min=today.isoformat() if campaign.due >= today else '')
            if error:
                db.session.rollback()
            return page, status, {'Cache-Control': 'no-store'}

        if request.method == 'GET':
            return show()
        if request.form.get('version') != version:
            return show('This notice changed. The latest saved version is shown below. Review it before editing again.', status=409)
        if locked and any(key in request.form for key in ('head', 'amount', 'month', 'due')):
            return show('This notice is already linked to student charges. You can change only the title and instructions.', status=409)
        try:
            changes = notice_text(general=True)
            if not locked:
                changes.update(notice_billing(previous=campaign))
        except ValueError as exc:
            return show(str(exc), draft=True, status=422)

        changed = [key for key, value in changes.items() if before[key] != value]
        if changed:
            for key in changed:
                setattr(campaign, key, changes[key])
            # Keep the creation fingerprint intact for idempotent creation
            # retries. Apply previews are instead tied to the latest content.
            db.session.add(Audit(action='Edit general payment notice', data=dict(
                campaign_id=cid, campus=notice.campus, fields=changed,
                previous_month=before['month'], month=campaign.month,
                previous_amount=sum(head['amount'] for head in before['heads']), amount=amount(campaign))))
            db.session.commit()
            flash('General notice updated. No challans, payments or messages were changed.', 'success')
        else:
            db.session.rollback()
            flash('No changes to save.', 'info')
        return redirect(url_for('special_fees.detail', cid=cid), code=303)

    @bp.post('')
    def create():
        action = request.form.get('action', 'individual')
        if action == 'save_notice':
            return save_notice()
        if action in ('preview_notice_apply', 'apply_notice'):
            return apply_notice(action == 'apply_notice')
        if action != 'individual':
            raise ValueError('Choose a supported special fee action.')
        token, fingerprint, data, selected, append_existing = validate_create()
        students = load_student_selection(selected)
        details = app.extensions['record_helpers']['raw_many']('student', list(students.values()))
        student_campuses = {sid: details.get(sid, {}).get('campus', '') for sid in students}
        for c in set(student_campuses.values()):
            access.require('fees.create', c)
        prior = SpecialFeeCampaign.query.filter_by(token=token).first()
        if prior:
            if not hmac.compare_digest(prior.fingerprint, fingerprint):
                abort(409, 'This form has already been used for a different voucher.')
            return redirect(url_for('special_fees.detail', cid=prior.id), code=303)
        existing = defaultdict(list)
        for bill in bill_rows(selected, data['month'], lock=True):
            existing[bill.student_id].append(bill)
        for student_id in selected:
            c = student_campuses[student_id]
            if existing[student_id]:
                if not append_existing:
                    raise ValueError('Some students already have a challan. Review the selection and explicitly allow adding to existing challans.')
                access.require('fees.adjust', c)
                bills = existing[student_id]
                if len(bills) != 1 or bills[0].frozen:
                    raise ValueError('One student has several or a frozen challan. Review before adding a fee; nothing was saved.')
        campaign = SpecialFeeCampaign(token=token, fingerprint=fingerprint, created=school_today(), **data)
        charges = {sid: SpecialFeeCharge(campaign=campaign, student_id=sid) for sid in students}
        db.session.add_all([campaign, *charges.values()])
        db.session.flush()
        floors = receipt_floors([b for bills in existing.values() for b in bills])
        for student_id, charge in charges.items():
            if existing[student_id]:
                bill = existing[student_id][0]
                attach(bill, [charge], receipt_floor=floors.get(bill.id,0))
            db.session.add(Audit(action='Create special fee notice', data=dict(
                student_id=student_id, campus=student_campuses[student_id], campaign_id=campaign.id,
                charge_id=charge.id, month=data['month'], amount=amount(campaign), bill_id=charge.bill_id,
                parent_notice=data['parent_notice'])))
        db.session.commit()
        flash(f'Voucher saved for {len(selected)} students. Printing does not record a payment.', 'success')
        return redirect(url_for('special_fees.detail', cid=campaign.id), code=303)

    def notice_scope(notice):
        scope = request.form.get('target_scope', '')
        c = request.form.get('target_campus', '')
        cls = request.form.get('target_class', '')
        staff = getattr(g, 'staff_principal', None) is not None
        if scope == 'school':
            if staff or notice.campus:
                abort(403, 'Only the owner can apply an institute-wide notice to the whole school.')
            if c or cls:
                raise ValueError('Remove campus and class when choosing Whole school.')
        elif scope in ('campus', 'class'):
            if not c:
                raise ValueError('Choose the campus to charge.')
            if c not in access.campuses('fees.view', 'fees.create') or notice.campus and c != notice.campus:
                abort(403, 'This notice cannot apply fees at the selected campus.')
            if scope == 'class':
                choices = app.extensions['record_helpers']['choices']().get('class_name', [])
                if not cls or cls not in {item[0] for item in choices}:
                    raise ValueError('Choose a configured class.')
            elif cls:
                raise ValueError('Remove class when choosing an entire campus.')
        else:
            raise ValueError('Choose a whole school, campus, or class scope first.')
        return scope, c, cls

    def notice_roster(scope, campus_name, class_name):
        campus_column = Details.data['campus'].as_string()
        q = (db.session.query(Student.id, Student.class_name, campus_column)
             .select_from(Student).outerjoin(Details, Details.student_id == Student.id)
             .filter(Student.status == 'Active'))
        if scope != 'school':
            q = q.filter(campus_column == campus_name)
        if scope == 'class':
            q = q.filter(Student.class_name == class_name)
        rows = [(sid, cls or '', campus_value or '') for sid, cls, campus_value in
                q.order_by(Student.id).limit(APPLY_LIMIT + 1).all()]
        if len(rows) > APPLY_LIMIT:
            raise ValueError(f'Apply to at most {APPLY_LIMIT:,} active students at once. Choose a smaller campus or class.')
        return rows

    def notice_review(notice, scope, *, lock):
        campaign = notice.campaign
        if campaign.month < school_today().strftime('%Y-%m') or campaign.due < school_today():
            raise ValueError('This notice can still be printed, but its billing month or deadline has passed. Save a new notice to add fees.')
        roster = notice_roster(*scope)
        rows = [sid for sid, _, _ in roster]
        # Cancelled charges count as previously assigned: replay must never
        # silently undo a cancellation or create a second charge.
        assigned = {}
        for batch in chunks(rows):
            assigned.update((sid, (cid, cancelled)) for sid, cid, cancelled in
                            db.session.query(SpecialFeeCharge.student_id, SpecialFeeCharge.id,
                                             SpecialFeeCharge.cancelled)
                            .filter(SpecialFeeCharge.campaign_id == campaign.id,
                                    SpecialFeeCharge.student_id.in_(batch)).all())
        missing = [sid for sid in rows if sid not in assigned]
        bills = bill_rows(missing, campaign.month, lock=lock)
        existing = defaultdict(list)
        for bill in bills:
            existing[bill.student_id].append(bill)
        granted = set(access.campuses('fees.adjust')) if getattr(g, 'staff_principal', None) is not None else None
        if any(granted is not None and c not in granted for sid, _, c in roster if sid in existing):
            abort(403, 'Adding to existing challans also requires permission to adjust fees at this campus.')
        if any(len(group) != 1 or group[0].frozen for group in existing.values()):
            raise ValueError('This scope includes a frozen challan or more than one challan for a student. Review the original challans before applying; nothing was changed.')
        if any(bill.total + amount(campaign) > MAX_INTEGER_PAISA for bill in bills):
            raise ValueError('A challan would exceed the supported amount. Nothing was changed.')
        signed_state = digest([campaign.id, campaign.fingerprint, notice_content(campaign), scope, roster, assigned,
                               sorted((bill.id, bill.version, bill.student_id, bill.total) for bill in bills)])
        return dict(state=signed_state, roster=roster, missing=missing, existing=existing, bills=bills,
                    count=len(rows), add_count=len(missing), linked=len(bills),
                    queued=len(missing) - len(bills), already=len(assigned),
                    cancelled=sum(cancelled for _, cancelled in assigned.values()))

    def preview_signer():
        return URLSafeTimedSerializer(app.secret_key, salt='special-fee-notice-apply-v1')

    def apply_notice(apply):
        raw = request.form.get('notice_id', '')
        if not re.fullmatch(r'[1-9][0-9]{0,9}', raw):
            abort(404)
        notice = visible_notices('fees.create').filter_by(campaign_id=int(raw)).first_or_404()
        scope = notice_scope(notice)
        review = notice_review(notice, scope, lock=apply)
        if not apply:
            return notice_detail(notice, review=review, scope=scope, approval=preview_signer().dumps(
                [review['state'], session['record_csrf']]))
        try:
            approved = preview_signer().loads(request.form.get('approval', ''), max_age=PREVIEW_TTL)
        except BadData:
            approved = None
        if request.form.get('confirm') != 'yes' or approved != [review['state'], session['record_csrf']]:
            abort(409, 'The preview is missing, expired or no longer matches the roster or challans. Preview again before applying.')
        if not review['add_count']:
            flash('No new students to charge in this scope. Existing and cancelled charges were left unchanged.', 'info')
            return redirect(url_for('special_fees.detail', cid=notice.campaign_id), code=303)
        missing = set(review['missing'])
        charges = [(c, SpecialFeeCharge(campaign=notice.campaign, student_id=sid))
                   for sid, _, c in review['roster'] if sid in missing]
        db.session.add_all(charge for _, charge in charges)
        db.session.flush()
        floors = receipt_floors(review['bills'])
        for _, charge in charges:
            if bills := review['existing'].get(charge.student_id):
                bill = bills[0]
                attach(bill, [charge], receipt_floor=floors.get(bill.id, 0))
        db.session.add(Audit(action='Apply general payment notice to challans', data=dict(
            campus=scope[1], class_name=scope[2], scope=scope[0], campaign_id=notice.campaign_id,
            month=notice.campaign.month, count=review['add_count'], linked=review['linked'],
            queued=review['queued'], amount_per_student=amount(notice.campaign))))
        db.session.commit()
        flash(f"{review['linked']} existing challans updated. {review['queued']} charges queued for generation. No payment was recorded and nothing was sent.", 'success')
        return redirect(url_for('special_fees.detail', cid=notice.campaign_id), code=303)

    def notice_detail(notice, *, review=None, scope=None, approval=None):
        staff = getattr(g, 'staff_principal', None) is not None
        campuses = access.campuses('fees.view', 'fees.create')
        if notice.campus:
            campuses = [c for c in campuses if c == notice.campus]
        campaign = notice.campaign
        choices = app.extensions['record_helpers']['choices']()
        # Registered cohort classes plus normal built-ins. A configured
        # class with no active learners can still be safely previewed.
        classes = sorted({x[0] for x in choices.get('class_name', [])})
        return render_template('special_fee_notice_detail.html', title='General Payment Notice', notice=notice,
                               campaign=campaign, campuses=campuses, classes=classes,
                               school_scope=not staff and not notice.campus, review=review, scope=scope,
                               approval=approval, max_apply=APPLY_LIMIT,
                               can_edit=not staff or notice.campus in access.campuses('fees.view', 'fees.update'),
                               can_print=not staff or access.has('fees.print', notice.campus),
                               can_apply=campaign.month >= school_today().strftime('%Y-%m') and campaign.due >= school_today(),
                               total=amount(campaign), exact_cash=exact_cash)

    def rows_for(cid, selected=None):
        query = scoped_charges().add_entity(Student).filter(SpecialFeeCharge.campaign_id == cid)
        if selected is not None:
            query = query.filter(SpecialFeeCharge.id.in_(selected))
        rows = query.order_by(Student.name, SpecialFeeCharge.id).all()
        if not rows or (selected is not None and len(rows) != len(selected)):
            abort(404)
        return rows

    def summaries(rows):
        bill_ids = {c.bill_id for c, _ in rows if c.bill_id}
        bills = {b.id: b for b in Bill.query.filter(Bill.id.in_(bill_ids)).all()} if bill_ids else {}
        details = app.extensions['record_helpers']['raw_many']('student', [student for _, student in rows])
        receipts = defaultdict(list)
        if bill_ids:
            for r in Receipt.query.filter(Receipt.bill_id.in_(bill_ids), Receipt.voided.is_(False)).order_by(Receipt.day, Receipt.id):
                receipts[r.bill_id].append(r)
        def for_charge(charge, student):
            bill = bills.get(charge.bill_id)
            total = amount(charge.campaign)
            parts = []
            paid, discount = 0, 0
            trusted = True
            if bill:
                indexes = [i for i, line in enumerate(bill.lines) if line.get('special_fee_charge_id') == charge.id]
                if len(indexes) != len(charge.campaign.heads):
                    trusted = False
                recorded_paid, recorded_discount = 0, 0
                for receipt in receipts[bill.id]:
                    recorded_paid += receipt.amount
                    recorded_discount += receipt.discount
                    if receipt.id <= charge.receipt_floor:
                        continue
                    allocations = saved_allocation(receipt, bill.lines)
                    if allocations is None:
                        # Other/chosen historical payments are not to be
                        # falsely attributed to a special voucher.
                        trusted = False
                        continue
                    p = sum(allocations[i][0] for i in indexes)
                    d = sum(allocations[i][1] for i in indexes)
                    if p:
                        parts.append(dict(receipt=receipt, paid=p, discount=d, mixed=p != receipt.amount))
                    paid += p
                    discount += d
                if (recorded_paid, recorded_discount) != (bill.paid, bill.discount):
                    trusted = False
            if charge.cancelled:
                state = 'Cancelled'
            elif not bill:
                state = 'Scheduled'
            elif not trusted:
                state = 'Review payment allocation'
            elif paid + discount >= total:
                state = 'Paid' if paid else 'Adjusted'
            elif paid or discount:
                state = 'Partly paid'
            else:
                state = 'Unpaid'
            student_campus = details.get(student.id, {}).get('campus', '')
            return dict(charge=charge, student=student, bill=bill, state=state, total=total,
                        paid=paid, discount=discount, remaining=total - paid - discount, parts=parts,
                        trusted=trusted, campus=student_campus,
                        can_issue=access.has('fees.update', student_campus),
                        can_pay=access.has('fees.pay', student_campus),
                        can_cancel=access.has('fees.adjust', student_campus))
        return [for_charge(c, s) for c, s in rows]

    @bp.get('/<int:cid>')
    def detail(cid):
        notice = visible_notices().filter_by(campaign_id=cid).first()
        if notice and request.args.get('view') != 'students':
            return notice_detail(notice)
        try:
            rows = rows_for(cid)
        except NotFound:
            if notice:
                flash('No student charges have been added yet. You can still print the notice.', 'info')
                return redirect(url_for('special_fees.detail', cid=cid), code=303)
            raise
        return render_template('special_fee_detail.html', title='Special Fee Vouchers', summaries=summaries(rows),
                               campaign=rows[0][0].campaign, general_notice=notice)

    def one(charge_id):
        row = scoped_charges().add_entity(Student).filter(SpecialFeeCharge.id == charge_id).first_or_404()
        return row[0], row[1]

    @bp.post('/charge/<int:charge_id>/issue')
    def issue(charge_id):
        charge, student = one(charge_id)
        c = campus(student.id)
        access.require('fees.update', c)
        if charge.cancelled or student.status != 'Active':
            raise ValueError('Only active special fee notices can be issued.')
        if charge.bill_id:
            bill = db.get_or_404(Bill, charge.bill_id)
        else:
            bills = bill_rows([student.id], charge.campaign.month, lock=True)
            if len(bills) > 1:
                raise ValueError('More than one challan exists. Review the original challans before issuing this fee.')
            if bills:
                access.require('fees.adjust', c)
                bill = bills[0]
            else:
                bill = Bill(student_id=student.id, month=charge.campaign.month, due=charge.campaign.due, lines=[],
                            source=f'{SPECIAL_ONLY}student:{student.id}:month:{charge.campaign.month}')
                db.session.add(bill)
            attach(bill, [charge])
            db.session.add(Audit(action='Issue special fee to challan', data=dict(
                student_id=student.id, campus=c, campaign_id=charge.campaign_id,
                charge_id=charge.id, bill_id=bill.id, amount=amount(charge.campaign))))
            db.session.commit()
            flash('Special fee issued. No payment was recorded.', 'success')
        if request.form.get('next') == 'payment' and access.has('fees.pay', c):
            return redirect(url_for('ops.pay', student_id=student.id, bill_id=bill.id, special_fee=charge.id), code=303)
        return redirect(url_for('special_fees.detail', cid=charge.campaign_id), code=303)

    @bp.post('/charge/<int:charge_id>/cancel')
    def cancel(charge_id):
        charge, student = one(charge_id)
        c = campus(student.id)
        access.require('fees.adjust', c)
        if charge.cancelled:
            return redirect(url_for('special_fees.detail', cid=charge.campaign_id), code=303)
        if charge.bill_id:
            bill = Bill.query.filter_by(id=charge.bill_id).with_for_update().populate_existing().first_or_404()
            item = summaries([(charge, student)])[0]
            if bill.frozen or not item['trusted'] or item['paid'] or item['discount']:
                raise ValueError('Reverse the linked payment or discount and unfreeze the challan before cancelling.')
            bill.lines = [dict(line, amount=0) if line.get('special_fee_charge_id') == charge.id else line for line in bill.lines]
        charge.cancelled = True
        db.session.add(Audit(action='Cancel special fee', data=dict(student_id=student.id, campus=c,
            campaign_id=charge.campaign_id, charge_id=charge.id, bill_id=charge.bill_id, amount=amount(charge.campaign))))
        db.session.commit()
        flash('Special fee cancelled. No payment was removed.', 'success')
        return redirect(url_for('special_fees.detail', cid=charge.campaign_id), code=303)

    def exact_cash(value):
        whole, fraction = divmod(int(value), 100)
        return f'{whole:,}.{fraction:02d}'

    def print_page(entries, mode, copies, *, parent_back=None, parent_school=None):
        return render_template('special_fee_print.html',
                               title='Special Fee Receipt' if mode == 'receipt' else 'Special Fee Voucher',
                               entries=entries, mode=mode, copies=copies,
                               back=parent_back or url_for('special_fees.detail', cid=entries[0]['charge'].campaign_id),
                               parent_school=parent_school, exact_cash=exact_cash)

    @bp.post('/<int:cid>/print')
    def print_batch(cid):
        mode = request.form.get('mode', '')
        raw = request.form.get('copies', '1').strip()
        if mode == 'notice':
            notice = visible_notices('fees.print').filter_by(campaign_id=cid).first_or_404()
            layout = request.form.get('layout', 'diary')
            if layout not in ('diary', 'full'):
                raise ValueError('Choose a compact diary slip or full-page notice.')
            raw_offset = request.form.get('print_offset', '0').strip()
            try:
                if not re.fullmatch(r'[0-9]+', raw) or not re.fullmatch(r'[0-9]+', raw_offset):
                    raise ValueError()
                requested, offset = int(raw), int(raw_offset)
                if not 0 <= offset < requested or offset % NOTICE_PRINT_PREVIEW_SIZE:
                    raise ValueError()
            except ValueError:
                raise ValueError('Enter a positive whole number of copies and open the preview again.') from None
            # The total is not capped; keep each rendered preview bounded so a
            # large request does not freeze the browser or build huge HTML.
            stop = min(offset + NOTICE_PRINT_PREVIEW_SIZE, requested)
            return render_template('special_fee_notice_print.html', title='General Payment Notice',
                                   notice=notice, campaign=notice.campaign, total=amount(notice.campaign),
                                   exact_cash=exact_cash, copies=stop - offset, layout=layout,
                                   full_page=layout == 'full', requested=requested,
                                   first_copy=offset + 1, last_copy=stop,
                                   back=url_for('special_fees.detail', cid=cid)), 200, {'Cache-Control': 'no-store'}
        if not re.fullmatch(r'[0-9]{1,3}', raw) or not 1 <= int(raw) <= BATCH_LIMIT:
            raise ValueError(f'Print between 1 and {BATCH_LIMIT} copies.')
        copies = int(raw)
        if mode not in ('voucher', 'receipt'):
            raise ValueError('Choose vouchers or receipts.')
        selected = ids('charge_ids')
        if not 1 <= copies * len(selected) <= BATCH_LIMIT:
            raise ValueError(f'Print no more than {BATCH_LIMIT} pages in one batch.')
        rows = summaries(rows_for(cid, selected))
        if any(r['charge'].cancelled for r in rows):
            raise ValueError('Do not print cancelled vouchers. Remove them from the selection.')
        if mode == 'receipt' and any(not r['parts'] or not r['trusted'] for r in rows):
            raise ValueError('A receipt requires a verified payment. Print a voucher for unpaid students.')
        return print_page(rows, mode, copies)

    def parent_rows(student_id):
        return (SpecialFeeCharge.query.join(SpecialFeeCampaign)
                .filter(SpecialFeeCharge.student_id == student_id, SpecialFeeCharge.cancelled.is_(False),
                        SpecialFeeCampaign.parent_notice.is_(True))
                .order_by(SpecialFeeCampaign.created.desc(), SpecialFeeCharge.id.desc()).limit(20).all())

    def parent_print(student, charge_id, back, school):
        charge = (SpecialFeeCharge.query.join(SpecialFeeCampaign)
                  .filter(SpecialFeeCharge.id == charge_id, SpecialFeeCharge.student_id == student.id,
                          SpecialFeeCharge.cancelled.is_(False), SpecialFeeCampaign.parent_notice.is_(True))
                  .first_or_404())
        return print_page(summaries([(charge, student)]), 'voucher', 1,
                          parent_back=back, parent_school=school)

    app.extensions['special_fee_helpers'] = dict(pending=pending, attach=attach, amount=amount,
        for_parent=parent_rows, parent_print=parent_print, scope_charge=one,
        assess=lambda charge,student:summaries([(charge,student)])[0])
    app.extensions['special_fee_models'] = dict(campaign=SpecialFeeCampaign, charge=SpecialFeeCharge, notice=SpecialFeeGeneralNotice)
    app.register_blueprint(bp)
