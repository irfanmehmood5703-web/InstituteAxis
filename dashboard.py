"""Personal dashboard layouts; saved preferences belong to one institute owner."""
from collections import Counter
from datetime import date
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from school_clock import school_today

# These are implemented live-data widgets, not a claim of all 37 reference tiles.
WIDGETS = [
    ('queries','Admissions','Admission Queries','queries','Saved admission enquiries.','/workspace/register/queries'),
    ('active','Admissions','Active Students','active','Students whose current status is Active.','/records/student'),
    ('classes','Admissions','Student Strength by Class',None,'Current active enrolment grouped by class.','/records/student'),
    ('capacity','Admissions','Admission Capacity',None,'Configured seat limits per campus, class and session, across sections. Only Active students occupy seats.','/workspace/admission-capacity'),
    ('collected','Finance','Total Collected','collected','All non-voided receipts, across all receipt dates.','/workspace/history'),
    ('expenses','Finance','Total Expenses · This Month','expenses','Net posted expense ledger entries for the current month.','/workspace/finance/ledger/report/ledger'),
    ('due','Finance','Unpaid Amount','due','Current challan total less payments and discounts; not a historical balance.','/workspace/history?view=defaulters'),
    ('unpaid','Finance','Unpaid Challans','unpaid','Challans with a positive current remaining balance.','/workspace/fees/payments'),
    ('defaulters','Finance','Fee Defaulters','defaulters','Distinct students with at least one outstanding challan.','/workspace/history?view=defaulters'),
    ('months','Finance','Month-wise Fee Chart',None,'Billed amounts and receipts against that bill month, for the current year.','/workspace/reports/fees/class-fees'),
    ('average','Exam & Attendance','Results Average','average','Mean of numeric paper percentages. Absent, leave and unmarked papers are excluded.','/workspace/examination/awards'),
    ('attendance','Exam & Attendance','Student Attendance Today',None,'Saved student attendance statuses today; unmarked pupils are not counted absent.','/workspace/reports/attendance/attendance-summary'),
    ('employees','HRM','Employee Status','active_employees','Employees whose current status is Active.','/records/employee'),
    ('pending','HRM','Pending Approvals','pending','All saved workspace workflows with Pending status.','/workspace/dashboard/pending'),
    ('staff','HRM','Staff Attendance · This Month',None,'Saved staff attendance entries from the start of this month through today.','/workspace/reports/attendance/staff-attendance-report'),
]
KEYS = [w[0] for w in WIDGETS]
MONEY = {'collected','due','expenses'}

# Stable identifiers are independent of widget IDs and changing period labels.
SUMMARY_CARDS = (
    ('students', 'Total Students', 'active', ''),
    ('active', 'Active Students', 'active', 'Active'),
    ('inactive', 'Inactive Students', 'active', 'Inactive'),
    ('waiting', 'Waiting Students', 'active', 'Waiting'),
    ('month-collected', 'This Month Collected', 'collected', None),
    ('period-remaining', 'Session / Year Remaining', 'due', None),
    ('total-dues', 'Total Dues', 'due', None),
)
SUMMARY_KEYS = [card[0] for card in SUMMARY_CARDS]


def complete_order(order, keys):
    """Keep valid positions and append missing/new entries without duplicates."""
    result = []
    if isinstance(order, (list, tuple)):
        for key in order:
            if key in keys and key not in result:
                result.append(key)
    return result + [key for key in keys if key not in result]


def default_layout():
    return dict(widgets=list(KEYS), pinned=[], mode='widgets', columns=3, compact=False, quick=True)


def normalise_layout(layout):
    # Older JSON preferences have neither summary_order nor full widget_order.
    # Derive them on read without changing the saved record or its version.
    layout = {**default_layout(), **layout}
    layout['widget_order'] = complete_order(layout.get('widget_order') or layout['widgets'], KEYS)
    layout['summary_order'] = complete_order(layout.get('summary_order'), SUMMARY_KEYS)
    return layout


def configure_dashboard(app, db):
    bp = Blueprint('dashboard_layout', __name__, url_prefix='/workspace/dashboard')

    class DashboardPreference(db.Model):
        owner_key = db.Column(db.String(60), primary_key=True)
        layout = db.Column(db.JSON, nullable=False)
        version = db.Column(db.Integer, nullable=False, default=1)
        __mapper_args__ = {'version_id_col':version}

    app.extensions['dashboard_preference_model'] = DashboardPreference

    def owner_key():
        if session.get('owner_id') and not session.get('demo') and not session.get('staff_id') and not getattr(g, 'staff_principal', None):
            return 'owner:'+str(session['owner_id'])
        return None

    def saved():
        key = owner_key()
        if key:
            record = db.session.get(DashboardPreference,key)
            return (record.layout,record.version) if record else (default_layout(),0)
        return session.get('dashboard_default',default_layout()),0

    def current():
        layout, version = saved()
        return normalise_layout(layout if owner_key() else session.get('dashboard_layout', layout)), version

    def save_owner_layout(key, layout, expected):
        record = db.session.get(DashboardPreference, key)
        if expected != (record.version if record else 0):
            raise ValueError('Dashboard settings changed on another device. Reload before editing again.')
        if record:
            record.layout = layout
        else:
            record = DashboardPreference(owner_key=key, layout=layout)
            db.session.add(record)
        db.session.commit()
        return record.version

    def validate():
        selected = request.form.getlist('widgets')
        order = request.form.getlist('order')
        pinned = request.form.getlist('pinned')
        summary_order = request.form.getlist('summary_order')
        if len(selected)!=len(set(selected)) or any(k not in KEYS for k in selected):
            raise ValueError('Choose valid dashboard widgets.')
        if len(order)!=len(set(order)) or any(k not in KEYS for k in order) or any(k not in order for k in selected):
            raise ValueError('Widget order is invalid. Reload the dashboard.')
        if len(pinned) != len(set(pinned)) or any(key not in order for key in pinned):
            raise ValueError('Choose valid widgets to show at the top.')
        if len(summary_order) != len(set(summary_order)) or any(k not in SUMMARY_KEYS for k in summary_order):
            raise ValueError('Summary card order is invalid. Reload the dashboard.')
        if request.form.get('mode') not in ('simple','widgets') or request.form.get('columns') not in ('1','2','3'):
            raise ValueError('Choose a valid dashboard mode and column count.')
        previous, _ = current()
        # Old forms may omit summary_order; keep saved positions. Preserve the
        # order of unchecked widgets so they return to their intended place.
        return dict(widgets=[k for k in order if k in selected or k in pinned], pinned=pinned,
                    widget_order=complete_order(order, previous['widget_order']),
                    summary_order=complete_order(summary_order, previous['summary_order']),
                    mode=request.form['mode'],columns=int(request.form['columns']),
                    compact=request.form.get('compact')=='on',quick=request.form.get('quick')=='on')

    @bp.before_request
    def csrf():
        import hmac
        if request.method=='POST':
            token = request.form.get('_csrf','')
            if not token or not hmac.compare_digest(token,session.get('record_csrf','')):
                abort(400,'Your form session expired. Reload the dashboard.')

    def render_dashboard():
        layout,version = current()
        # Existing saved layouts can choose the new expense tile via Add Widgets.
        catalog = {w[0]:dict(key=w[0],group=w[1],label=w[2],stat=w[3],note=w[4],link=w[5],money=w[0] in MONEY) for w in WIDGETS}
        today=school_today()
        catalog['expenses']['link']=url_for('ledger.report',mode='ledger',**{'from':today.replace(day=1).isoformat(),'to':today.isoformat()})
        catalog['attendance']['link']+=f'?from={today}&to={today}'
        catalog['staff']['link']+=f'?from={today.replace(day=1)}&to={today}'
        access=app.extensions.get('general_tools_helpers')
        visible=access['allowed']() if access else None
        if visible is not None:
            catalog={k:v for k,v in catalog.items() if access['legacy'].get(k) in visible}
        quick = ('active', 'collected', 'due')
        if visible is not None:
            quick = {key for key in quick if access['legacy'].get(key) in visible}
        selected = [catalog[k] for k in layout['widgets'] if k in catalog]
        pinned_keys = set(layout.get('pinned', []))
        top_widgets = [item for item in selected if item['key'] in pinned_keys]
        lower_widgets = [item for item in selected if item['key'] not in pinned_keys]
        ordered = [catalog[k] for k in layout['widget_order'] if k in catalog]
        summary_catalog = {key: dict(key=key, label=label, status=status)
                           for key, label, permission, status in SUMMARY_CARDS if permission in quick}
        summary_cards = [summary_catalog[k] for k in layout['summary_order'] if k in summary_catalog]
        scope = (getattr(g,'school_identity',None) or {}).get('scope','demo')
        scope += ':'+str(session.get('owner_id','demo'))
        selected_keys={item['key'] for item in selected}
        show_cashflow='months' in selected_keys
        stats=app.extensions['operation_helpers']['dashboard'](cover_day=today,include_cashflow=show_cashflow)
        if 'collected' in quick:
            from decimal import Decimal
            import hashlib
            historical_owner='owner:'+str(session['owner_id']) if session.get('owner_id') else 'demo:'+hashlib.sha256(session.get('record_csrf','').encode()).hexdigest()
            Historical=app.extensions['historical_payment_batch_model']
            allocations=[row for batch in Historical.query.filter_by(owner=historical_owner).all() for row in batch.data.get('receipts',[])]
            stats['historical_collected']=int(sum((Decimal(row['amount']) for row in allocations),Decimal('0'))*100)
            stats['historical_count']=len(allocations)
            stats['combined_collected']=stats['collected']+stats['historical_collected']
        remaining = stats['remaining_months']
        month_remaining = remaining.get(today.strftime('%Y-%m'), 0)
        session_dues = None
        if 'due' in quick:
            profile = db.session.get(app.extensions['institute_setup_models']['profile'], 1)
            setup = (profile.data or {}) if profile else {}
            try:
                start = date.fromisoformat(setup.get('year_start', ''))
                end = date.fromisoformat(setup.get('year_end', ''))
            except (TypeError, ValueError):
                start = end = None

            is_current = start is not None and start <= today <= end
            notice = None
            if not is_current:
                if start is None or start > end:
                    notice = 'Set the current academic year dates in Institute Setup.'
                elif end < today:
                    notice = f'The saved academic year ended {end:%d %b %Y}. Update the dates in Institute Setup.'
                else:
                    notice = f'The saved academic year starts {start:%d %b %Y}. Update the dates in Institute Setup if needed.'
                start, end = date(today.year, 1, 1), date(today.year, 12, 31)

            first_month, last_month = (day.strftime('%Y-%m') for day in (start, end))
            session_dues = dict(
                name=setup.get('current_session') if is_current else '',
                amount=sum(balance for month, balance in remaining.items() if first_month <= month <= last_month),
                url=url_for('ops.history', view='defaulters', **{'from': first_month, 'to': last_month}),
                period=f'{start:%b %Y} – {end:%b %Y}',
                year=today.year,
                is_current=is_current,
                notice=notice,
            )
        if show_cashflow or 'expenses' in selected_keys:
            models=app.extensions['ledger_models']
            J,L=models['journal'],models['line']
            start=date(today.year,1,1) if show_cashflow else today.replace(day=1)
            cash_expenses=Counter()
            rows=db.session.query(J.day,L.debit,L.credit).join(L,L.journal_id==J.id).filter(
                J.day>=start,J.day<=today,L.snapshot['account_class'].as_string()=='Expense')
            for day,debit,credit in rows:
                cash_expenses[day.month]+=debit-credit
            if 'expenses' in selected_keys:
                stats['expenses']=cash_expenses[today.month]
            if show_cashflow:
                cash_received=stats['cash_received_by_month']
                stats['monthly_cashflow']=[dict(
                    month=date(today.year,m,1).strftime('%b %Y'),received=cash_received[m],
                    expenses=cash_expenses[m],net=cash_received[m]-cash_expenses[m]
                ) for m in range(1,today.month+1)]
        if 'capacity' in selected_keys:stats['capacity_rows']=app.extensions['admission_capacity']['rows']()
        return render_template('dashboard.html',title='Dashboard',stats=stats,dashboard_date=today,
                               month_remaining=month_remaining,session_dues=session_dues,
                               uncovered_periods=app.extensions['class_cover_helpers']['uncovered'](today, has_absence=stats['cover_absence']),
                               layout=layout,layout_version=version,top_widgets=top_widgets,
                               widgets=lower_widgets,catalog=ordered,scope=scope,
                               personal=owner_key() is not None,legacy_quick=quick,summary_cards=summary_cards,
                               groups=list(dict.fromkeys(w[1] for w in WIDGETS)))

    @bp.route('/pending')
    def pending():
        from module_catalog import TITLES,SCHEMAS
        model=app.extensions['ops_models']['workflow']
        rows=model.query.filter_by(status='Pending').order_by(model.id).all()
        links={kind:url_for('ops.register',kind=kind) for kind in SCHEMAS}
        links['salary-plans']=url_for('ops.plans')
        links['staff-payment-approval'] = url_for('staff_access.payment_requests')
        titles = {**TITLES, 'staff-payment-approval': 'Challan Payment Approval'}
        return render_template('dashboard_pending.html',title='Pending Approvals',rows=rows,titles=titles,links=links)

    @bp.route('/layout',methods=['POST'])
    def update():
        action = request.form.get('action')
        key = owner_key()
        autosave = action == 'autosave'
        try:
            if action in ('simple','widgets'):
                layout, version = current()
                layout = dict(layout, mode=action)
                if key:
                    save_owner_layout(key, layout, version)
                else:
                    session['dashboard_layout'] = layout
            elif action=='restore':
                session.pop('dashboard_layout', None)
            elif action in ('apply','default','autosave'):
                layout = validate()
                if key:
                    version = save_owner_layout(key, layout, int(request.form.get('version', '-1')))
                    if autosave:
                        return jsonify(version=version)
                elif action=='default':
                    session['dashboard_default'] = layout
                    session.pop('dashboard_layout', None)
                elif not autosave:
                    session['dashboard_layout'] = layout
                else:
                    raise ValueError('Sign in as an owner to sync your dashboard settings.')
            else:
                raise ValueError('Choose a dashboard action.')
        except (ValueError,IntegrityError,StaleDataError) as error:
            db.session.rollback()
            message = str(error) if isinstance(error,ValueError) else 'Dashboard settings changed on another device. Reload before editing again.'
            if autosave:
                return jsonify(error=message),422
            return render_template('operation_error.html',title='Check dashboard settings',
                                   error=message),422
        flash('Dashboard settings saved.' if key or action=='default' else 'Dashboard view updated.','success')
        return redirect(url_for('ops.dashboard'))

    app.extensions['dashboard_render'] = render_dashboard
    app.register_blueprint(bp)
