"""Institute/campus print settings; monetary values always come from saved bills."""
import hmac,re,io,base64,json
import qrcode
from collections import OrderedDict
from challan_carryover import prior_challan_totals
from special_fees import is_special_only
from flask import Blueprint,abort,g,render_template,request,session,redirect,url_for,send_file
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

DEFAULTS=dict(layout='landscape',primary='#176b4a',secondary='#e7f3ec',paper='#ffffff',ink='#243c30',
              copy_1='Student Copy',copy_2='Bank Copy',copy_3='Office Copy',
              address='',contact='',bank_name='',account_title='',account_no='',iban='',
              note='',footer='Received by: __________     Stamp & Signature: __________',
              show_challan_qr=True,show_logo=True,show_address=True,show_contact=True,show_father=True,show_photo=True,
              hide_zero=True,hide_status=False,consumer_mode='bill',consumer_prefix='SF',payment_url='',show_payment_qr=False)
FLAGS=('show_challan_qr','show_logo','show_address','show_contact','show_father','show_photo','hide_zero','hide_status','show_payment_qr')
TEXT_LIMITS=dict(copy_1=60,copy_2=60,copy_3=60,address=500,contact=200,bank_name=160,account_title=160,account_no=100,iban=100,note=1500,footer=500)


def color_luminance(color):
    rgb = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
              for channel in rgb]
    return sum(channel * weight for channel, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


def readable_challan_ink(ink, background):
    foreground, surface = color_luminance(ink), color_luminance(background)
    if (max(foreground, surface) + 0.05) / (min(foreground, surface) + 0.05) >= 4.5:
        return ink
    dark_contrast = (surface + 0.05) / 0.05
    light_contrast = 1.05 / (surface + 0.05)
    return '#000000' if dark_contrast >= light_contrast else '#ffffff'


def configure_challan_branding(app,db,Student):
    app.jinja_env.filters['readable_challan_ink'] = readable_challan_ink
    bp=Blueprint('challan_branding',__name__,url_prefix='/workspace/core/fees/challan-branding')
    Item=app.extensions['school_settings_models']['item'];rm=app.extensions['record_models'];ops=app.extensions['ops_models']
    def campuses():return sorted({r.value for r in rm['settings'].query.filter_by(category='campus').all()})
    def rows():return Item.query.filter_by(kind='challan-branding',name='Fee Challan').all()
    def saved(scope):return next((r for r in rows() if r.scope==scope),None)
    def settings(scope,all_rows=None):
        found={r.scope:r for r in (rows() if all_rows is None else all_rows)}
        row=found.get(scope) or found.get('')
        return {**DEFAULTS,**(row.data if row else {})}
    def parse():
        data={}
        for key,limit in TEXT_LIMITS.items():
            value=request.form.get(key,'').strip()
            if len(value)>limit:raise ValueError('Too long: '+key.replace('_',' ')+'.')
            data[key]=value
        labels=[data['copy_'+str(i)].casefold() for i in range(1,4) if data['copy_'+str(i)]]
        if not labels or len(labels)!=len(set(labels)):raise ValueError('Enter one to three distinct copy labels; blank labels omit that copy.')
        for key in ('primary','secondary','paper','ink'):
            value=request.form.get(key,'')
            if not re.fullmatch(r'#[0-9a-fA-F]{6}',value):raise ValueError('Choose a valid six-digit theme color.')
            data[key]=value.lower()
        data['layout']=request.form.get('layout','')
        if data['layout'] not in ('landscape','portrait'):raise ValueError('Choose A4 landscape or portrait.')
        data.update({key:request.form.get(key)=='1' for key in FLAGS})
        if request.form.get('zero_visibility') == 'show':
            data['hide_zero'] = request.form.get('show_zero') != '1'
        data['consumer_mode']=request.form.get('consumer_mode','bill')
        if data['consumer_mode'] not in ('bill','family'):raise ValueError('Choose one consumer reference per challan or family.')
        data['consumer_prefix']=request.form.get('consumer_prefix','SF').strip().upper()
        if not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{0,19}',data['consumer_prefix']):raise ValueError('Use a consumer prefix of 1–20 letters, digits or hyphens.')
        data['payment_url']=app.extensions['challan_consumer_helpers']['validate_url'](request.form.get('payment_url','').strip())
        if data['show_payment_qr'] and not data['payment_url']:raise ValueError('Enter the school’s HTTPS bank/payment link before enabling its QR code.')
        return data
    @bp.before_request
    def protect():
        if request.method=='POST':
            token=request.form.get('_csrf','')
            if not token or not hmac.compare_digest(token,session.get('record_csrf','')):abort(400,'Reload this form.')
            app.extensions['admission_capacity']['lock']()
    @bp.errorhandler(ValueError)
    def invalid(error):
        db.session.rollback();return render_template('operation_error.html',title='Check challan branding',error=str(error)),422
    @bp.route('',methods=['GET','POST'])
    def index():
        scope=request.values.get('campus','')
        if scope and scope not in campuses():raise ValueError('Choose a configured campus.')
        row=saved(scope)
        if request.method=='POST':
            action=request.form.get('action')
            if action not in ('save','reset','preview'):raise ValueError('Choose Save, Preview or Reset.')
            if request.form.get('version')!=str(row.version if row else 0):raise ValueError('These settings changed. Reload before saving.')
            data=parse() if action!='reset' else None
            if action=='preview':
                # Fictional preview only. Do not read or mutate a student's financial record.
                return render_template('challan_branding_preview.html',title='Challan branding preview',config=data,school=app.extensions['branding_values']['school'](scope),campus=scope,preview_reference_qr=reference_qr(type('PreviewBill',(),{'id':'DEMO'})(),'PREVIEW-SF-DEMO') if data['show_challan_qr'] else '')
            before=dict(row.data) if row else None
            if action=='reset':
                if row:db.session.delete(row)
            elif row:row.data=data
            else:db.session.add(Item(kind='challan-branding',scope=scope,name='Fee Challan',data=data))
            db.session.add(ops['audit'](action='Reset challan branding' if action=='reset' else 'Save challan branding',data=dict(campus=scope,before=before,after=data,owner_id=session.get('owner_id'))))
            try:db.session.commit()
            except (IntegrityError,StaleDataError):db.session.rollback();raise ValueError('Another save changed these settings. Reload before retrying.')
            return redirect(url_for('challan_branding.index',campus=scope))
        return render_template('challan_branding.html',title='Challan branding',config=settings(scope),row=row,campus=scope,campuses=campuses(),flags=FLAGS)

    def reference_qr(bill,consumer):
        # Identifiers only; this QR grants no login or payment authority.
        payload=json.dumps(dict(type='InstituteAxis fee challan',challan=str(bill.id),reference=consumer or ''),sort_keys=True,separators=(',',':'))
        return inline_qr(payload)

    def inline_qr(value):
        stream=io.BytesIO();qrcode.make(value).save(stream,format='PNG')
        return 'data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode('ascii')

    @bp.get('/student-photo/<int:bill_id>')
    def student_photo(bill_id):
        bill=db.get_or_404(ops['bill'],bill_id);student=db.get_or_404(Student,bill.student_id)
        details=app.extensions['record_helpers']['raw_many']('student',[student]).get(student.id,{})
        if not settings(details.get('campus',''))['show_photo']:
            try:
                scope = photo_override_signer().loads(request.args.get('print_token', ''), max_age=3600)
            except BadData:
                abort(404)
            if scope != photo_override_scope(bill):
                abort(404)
        fid=app.extensions['branding_values']['prefetch_photos']('student',[student]).get(('student',student.id))
        if not fid:abort(404)
        photo=db.get_or_404(rm['file'],fid)
        if photo.mime not in ('image/jpeg','image/png','image/webp'):abort(404)
        response=send_file(io.BytesIO(photo.content),mimetype=photo.mime)
        response.headers['Cache-Control']='no-store';response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Content-Security-Policy']="default-src 'none'; sandbox"
        return response

    def photo_override_signer():
        return URLSafeTimedSerializer(app.secret_key, salt='challan-print-photo-v1')

    def photo_override_scope(bill):
        school = getattr(g, 'school_identity', None) or {}
        return [school.get('scope') or school.get('code'), bill.id, bill.student_id]

    def print_context(bills,action,form):
        students={s.id:s for s in Student.query.filter(Student.id.in_({b.student_id for b in bills})).all()}
        details=app.extensions['record_helpers']['raw_many']('student',list(students.values()))
        brand=app.extensions['branding_values'];consumers=app.extensions['challan_consumer_helpers']['many'](bills);all_rows=rows()
        photo_option = form.get('print_student_photo')
        campuses = {d.get('campus', '') for d in details.values()} | {''}
        photo_defaults = {campus: settings(campus, all_rows)['show_photo'] for campus in campuses}
        photo_students = [s for s in students.values() if photo_option == 'show' or (
            photo_option != 'hide' and photo_defaults[details.get(s.id, {}).get('campus', '')])]
        photos = brand['prefetch_photos']('student', photo_students) if photo_students else {}
        # Only the latest monthly statement for each student shows the
        # cumulative balance when several months are selected for printing.
        latest_selected = {}
        if action != 'family':
            for bill in sorted(bills, key=lambda b: (b.month, b.id)):
                if not is_special_only(bill):
                    latest_selected[bill.student_id] = bill
        previous = prior_challan_totals(ops['bill'], {
            sid: bill.month for sid, bill in latest_selected.items()})
        groups=OrderedDict()
        for bill in sorted(bills,key=lambda b:(b.student_id,b.month,b.id)):
            s=students[bill.student_id];d=details.get(s.id,{});campus=d.get('campus','')
            # Blank family IDs are never treated as one family; campus scopes remain separate.
            key=(campus,'family',str(d['family_no'])) if action=='family' and d.get('family_no') else (campus,'student',s.id) if action=='family' else (campus,'bill',bill.id)
            if key not in groups:
                config=settings(campus,all_rows)
                if photo_option in ('show', 'hide'):
                    config['show_photo'] = photo_option == 'show'
                if action in ('horizontal','vertical'):config['layout']='portrait' if action=='horizontal' else 'landscape'
                if form.get('print_options_present')=='1':
                    for flag in ('hide_zero','hide_status','show_payment_qr'):config[flag]=bool(form.get(flag))
                    if form.get('zero_visibility') == 'show':
                        config['hide_zero'] = form.get('show_zero') != '1'
                groups[key]=dict(config=config,school=brand['school'](campus),campus=campus,entries=[],family=d.get('family_no','') if action=='family' else '',total=0)
            photo = ''
            if photos.get(('student', s.id)):
                print_token = (photo_override_signer().dumps(photo_override_scope(bill))
                               if not photo_defaults[campus] else None)
                photo = url_for('challan_branding.student_photo', bill_id=bill.id, print_token=print_token)
            groups[key]['entries'].append(dict(bill=bill,student=s,previous_dues=(
                previous.get(s.id, 0) if latest_selected.get(s.id) is bill else 0),details=d,photo=photo,reference_qr=reference_qr(bill,consumers.get(bill.id,'')) if groups[key]['config']['show_challan_qr'] else '',consumer=consumers.get(bill.id,''),payment_qr=url_for('challan_payment_qr',bill_id=bill.id) if app.extensions['challan_consumer_helpers']['payment_url'](bill,consumers.get(bill.id,''),groups[key]['config']) else ''))
            groups[key]['total']+=bill.remaining
        arrangement = {'horizontal': 'vertical', 'vertical': 'horizontal'}.get(action)
        return dict(sheets=list(groups.values()), print_arrangement=arrangement)
    app.extensions['challan_branding_helpers']=dict(settings=settings,print_context=print_context,reference_qr=reference_qr,inline_qr=inline_qr)
    app.register_blueprint(bp)
