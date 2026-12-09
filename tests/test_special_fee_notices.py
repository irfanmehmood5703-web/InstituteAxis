"""Anonymous school notices and deliberately confirmed special-fee charges."""
from datetime import timedelta
import html
import re
from unittest import TestCase, mock

from tests import test_special_fees as fixture
from app import app, db, Student
from school_clock import school_today

PATH = fixture.PATH


def approval(page):
    return html.unescape(re.search(rb'name="approval" value="([^"]+)"', page.data)[1].decode())

def edit_version(page):
    return re.search(rb'name="version" value="([0-9a-f]{64})"', page.data)[1].decode()


class GeneralNoticeTests(TestCase):
    setUp = fixture.SpecialFeeTests.setUp
    tearDown = fixture.SpecialFeeTests.tearDown
    tenant = fixture.SpecialFeeTests.tenant
    token = fixture.SpecialFeeTests.token
    owner = fixture.SpecialFeeTests.owner
    post = fixture.SpecialFeeTests.post
    credential = fixture.SpecialFeeTests.credential
    parent = fixture.SpecialFeeTests.parent
    password = fixture.SpecialFeeTests.password
    form = fixture.SpecialFeeTests.form
    charge = fixture.SpecialFeeTests.charge
    plan = fixture.SpecialFeeTests.plan
    generate = fixture.SpecialFeeTests.generate
    bill_stats = fixture.SpecialFeeTests.bill_stats

    def save(self, **extra):
        data = self.form(students=(), action='save_notice') | extra
        page = self.post(PATH, data)
        self.assertEqual(page.status_code, 303, page.data[-1000:])
        return page.location, data

    def count(self, model):
        return self.tenant(lambda: app.extensions['special_fee_models'][model].query.count())

    def scope(self, url, scope='school', campus='', cls=''):
        return dict(notice_id=url.rsplit('/', 1)[1], target_scope=scope, target_campus=campus, target_class=cls)

    def preview(self, target):
        return self.post(PATH, dict(action='preview_notice_apply', **target))

    def apply(self, target, token, **kwargs):
        return self.post(PATH, dict(action='apply_notice', approval=token, **target) | kwargs)

    def seed_student(self, suffix, campus, cls='One', status='Active'):
        student = Student(admission_no='S'+str(suffix), name='Fictional Added '+str(suffix),
                          class_name=cls, status=status)
        db.session.add(student)
        db.session.flush()
        db.session.add(self.rm['student'](student_id=student.id, data={'campus': campus}))

    def dashboard(self):
        return self.tenant(lambda: app.extensions['operation_helpers']['dashboard']())

    def test_draft_print_and_reprint_independent_of_any_charges(self):
        self.tenant(lambda: Student.query.update({'status': 'Inactive'}))
        self.assertIn(b'General Payment Notice', self.c.get(PATH).data)
        form = self.c.get(PATH+'?mode=notice')
        self.assertIn(b'Create a general payment notice', form.data)
        self.assertNotIn(b'name="student_ids"', form.data)
        location, data = self.save(title='School Day <2027>', message='Please pay by the school office.\nشکریہ',
                                   student_ids=['1', '2'], parent_notice='yes', append_existing='yes',
                                   head=['School Day fee', 'Work pack'], amount=['1000.50', '250.05'])
        self.assertEqual(self.post(PATH, data).location, location)
        self.assertEqual(self.post(PATH, {**data, 'title':'Different notice'}).status_code, 409)
        self.assertEqual((self.count('campaign'), self.count('notice'), self.count('charge')), (1, 1, 0))
        page = self.c.get(location)
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'PKR 1,250.55', page.data)
        self.assertIn(b'School Day &lt;2027&gt;', self.c.get(PATH+'?mode=notice').data)
        self.assertNotIn(b'School Day &lt;2027&gt;', self.c.get(PATH).data)
        for copies in (1, 2, 200, 205):
            printed = self.post(location+'/print', dict(mode='notice', copies=str(copies)))
            self.assertEqual(printed.status_code, 200)
            self.assertEqual(printed.headers['Cache-Control'], 'no-store')
            self.assertEqual(printed.data.count(b'special-diary-slip'), copies)
            self.assertIn(b'Fictional School', printed.data)
            self.assertIn('شکریہ'.encode(), printed.data)
            self.assertIn(b'School Day &lt;2027&gt;', printed.data)
            self.assertNotIn(b'<2027>', printed.data)
            self.assertNotIn(b'Fictional Child', printed.data)
            self.assertNotIn(b'Name / Class', printed.data)
            self.assertIn(b'This is not a receipt.', printed.data)
        for invalid in ('0', '2.5', '1e1', '-1'):
            self.assertEqual(self.post(location+'/print', dict(mode='notice', copies=invalid)).status_code, 422)
        self.assertIn(b'special-full-page', self.post(location+'/print', dict(mode='notice', layout='full')).data)
        result = self.preview(self.scope(location))
        self.assertIn(b'No new active students to charge', result.data)
        self.assertFalse(self.bill_stats())
        self.assertEqual(self.tenant(lambda: self.ops['receipt'].query.count()), 0)
        stats = self.dashboard()
        self.assertEqual((stats['due'], stats['collected']), (0,0))

    def test_large_print_runs_continue_without_reentering_total_or_posting_fees(self):
        location, _ = self.save(title='Sports Day')
        detail = self.c.get(location)
        self.assertNotRegex(detail.data, rb'name="copies"[^>]+max=')
        data = dict(mode='notice', copies='1205', layout='full')
        first = self.post(location+'/print', data)
        second = self.post(location+'/print', {**data, 'print_offset':'500'})
        last = self.post(location+'/print', {**data, 'print_offset':'1000'})
        for p, expected, start, stop, next_batch in ((first,500,1,500,True),
                (second,500,501,1000,True), (last,205,1001,1205,False)):
            self.assertEqual(p.status_code, 200)
            self.assertEqual(p.data.count(b'special-diary-slip special-full-page'), expected)
            self.assertIn(f'Copies {start:,}–{stop:,} of 1,205'.encode(), p.data)
            self.assertEqual(b'Open next print batch' in p.data, next_batch)
            self.assertNotIn(b'Fictional Child', p.data)
        for invalid in ('-500', '123', '1500'):
            self.assertEqual(self.post(location+'/print', {**data,'print_offset':invalid}).status_code,422)
        self.assertEqual(self.post(location+'/print',dict(mode='voucher',copies='205')).status_code,422)
        self.assertEqual(self.count('charge'), 0)
        self.assertFalse(self.bill_stats())

    def test_school_application_updates_and_queues_then_merges_one_challan(self):
        for sid in (1, 2):
            self.plan(sid)
        self.tenant(lambda: self.seed_student('3', 'North', status='Inactive'))
        self.assertEqual(self.generate('1').status_code, 302)
        bid = self.bill_stats()[0][0]
        location, _ = self.save()
        target = self.scope(location)
        preview = self.preview(target)
        self.assertEqual(preview.status_code, 200)
        for line in (b'Active students in this scope</dt><dd>2', b'Existing challans to update</dt><dd>1',
                     b'Charges to add on generation</dt><dd>1', b'New charges</dt><dd>2',
                     b'PKR 2,000.00'):
            self.assertIn(line, preview.data)
        self.assertNotIn(b'Fictional Child', preview.data)
        self.assertEqual(self.count('charge'), 0)
        self.assertEqual(self.apply(target, approval(preview)).status_code, 409)
        self.assertEqual(self.apply(target, approval(preview) + 'wrong', confirm='yes').status_code, 409)
        self.assertEqual(self.apply(target, approval(preview), confirm='yes').status_code, 303)
        self.assertEqual(self.apply(target, approval(preview), confirm='yes').status_code, 409)
        replay = self.preview(target)
        self.assertIn(b'Already assigned (including cancelled)</dt><dd>2', replay.data)
        self.assertIn(b'New charges</dt><dd>0', replay.data)
        self.assertEqual(self.count('charge'), 2)
        self.assertEqual(self.bill_stats(1)[0][:4], (bid, 0, 420000, 420000))
        self.assertFalse(self.bill_stats(2))
        self.assertEqual(self.dashboard()['due'], 420000)
        self.assertIn(b'data-special-due="100000"', self.c.get('/workspace/student-fee-plans/generate').data)
        for _ in range(2):
            self.assertEqual(self.generate('2').status_code, 302)
        self.assertEqual(len(self.bill_stats(2)), 1)
        self.assertEqual(self.bill_stats(2)[0][1:4], (0, 420000, 420000))
        stats = self.dashboard()
        self.assertEqual((stats['due'], stats['collected']), (840000,0))
        self.assertEqual(self.tenant(lambda: self.ops['receipt'].query.count()), 0)
        parent = self.parent().get('/parents/PARENT-TEST/app/notifications?sid=1')
        self.assertNotIn(b'School trip', parent.data)
        self.assertNotIn(b'/special-fees/', parent.data)

    def test_class_scope_is_exact_and_swap_of_same_roster_size_invalidates_preview(self):
        self.tenant(lambda: (self.seed_student('3', 'North', cls='Two'),
                            self.seed_student('4', 'South'),
                            db.session.add(self.rm['settings'](category='class_name',value='Two',class_name=''))))
        location, _ = self.save()
        target = self.scope(location, 'class', 'North', 'One')
        preview = self.preview(target)
        self.assertIn(b'Active students in this scope</dt><dd>2', preview.data)
        self.assertEqual(self.apply({**target, 'target_class':'Two'}, approval(preview), confirm='yes').status_code, 409)
        def swap():
            s1 = db.session.get(Student, 1)
            s1.class_name = 'Two'
            s3 = db.session.get(Student, 3)
            s3.class_name = 'One'
        self.tenant(swap)
        self.assertEqual(self.apply(target, approval(preview), confirm='yes').status_code, 409)
        self.assertEqual(self.count('charge'), 0)
        fresh = self.preview(target)
        self.assertEqual(self.apply(target, approval(fresh), confirm='yes').status_code, 303)
        cid = int(target['notice_id'])
        self.assertTrue(self.charge(cid, 2))
        cancelled = self.charge(cid, 3)
        self.assertEqual(self.post(f'{PATH}/charge/{cancelled}/cancel').status_code, 303)
        self.assertIn(b'Cancelled and left unchanged</dt><dd>1', self.preview(target).data)
        self.assertEqual(self.count('charge'), 2)
        wider = self.scope(location,'campus','North')
        self.assertIn(b'New charges</dt><dd>1', self.preview(wider).data)
        self.assertEqual(self.preview({**wider, 'target_class':'One'}).status_code, 422)
        self.assertEqual(self.preview(self.scope(location, 'school', 'North')).status_code, 422)
        self.assertIn(b'Fictional Added 3',self.c.get(location+'?view=students').data)

    def test_existing_challan_version_and_freeze_fail_closed_with_no_partial_writes(self):
        for sid in (1, 2):
            self.plan(sid)
        self.assertEqual(self.generate('1','2').status_code, 302)
        location, _ = self.save()
        target = self.scope(location)
        signed = approval(self.preview(target))
        self.tenant(lambda: setattr(self.ops['bill'].query.filter_by(student_id=2).one(), 'frozen', True))
        self.assertEqual(self.apply(target, signed, confirm='yes').status_code, 422)
        self.assertEqual(self.count('charge'), 0)
        self.assertEqual(self.bill_stats(1)[0][2], 320000)
        self.tenant(lambda: setattr(self.ops['bill'].query.filter_by(student_id=2).one(), 'frozen', False))
        self.assertEqual(self.apply(target, signed, confirm='yes').status_code, 409)
        self.assertEqual(self.count('charge'), 0)

    def test_bulk_is_not_limited_to_print_copy_cap_and_large_scope_fails_whole(self):
        self.tenant(lambda: [self.seed_student(i, 'North') for i in range(3, 211)])
        location, _ = self.save()
        target = self.scope(location)
        with mock.patch('special_fees.APPLY_LIMIT', new=209):
            self.assertEqual(self.preview(target).status_code, 422)
            self.assertEqual(self.count('charge'), 0)
        preview = self.preview(target)
        self.assertIn(b'Active students in this scope</dt><dd>210', preview.data)
        self.assertEqual(self.apply(target, approval(preview), confirm='yes').status_code, 303)
        self.assertEqual(self.count('charge'), 210)
        self.assertFalse(self.bill_stats())

    def test_notice_and_preview_cannot_cross_tenants_or_sessions(self):
        location, _ = self.save()
        target = self.scope(location)
        preview = self.preview(target)
        self.H['provision']('OTHER-NOTICE', 'Other fictional school','owner@example.invalid',self.password)
        other = self.owner('OTHER-NOTICE')
        self.assertEqual(other.get(location).status_code, 404)
        self.assertEqual(self.post(location+'/print', dict(mode='notice'), c=other).status_code, 404)
        self.assertEqual(self.post(PATH, dict(action='apply_notice', approval=approval(preview),
                                              confirm='yes', **target), c=other).status_code, 404)
        new_session = self.owner()
        self.assertEqual(self.post(PATH, dict(action='apply_notice', approval=approval(preview),
                                              confirm='yes', **target), c=new_session).status_code, 409)
        self.assertEqual(self.count('charge'), 0)

    def test_edit_draft_in_place_updates_print_and_requires_a_fresh_charge_preview(self):
        location, original = self.save(title='Sports Day', head=['Activity fee', 'Booklet'],
                                       amount=['1000.00', '25.75'])
        edit = location + '/edit'
        self.assertIn(edit.encode(), self.c.get(PATH+'?mode=notice').data)
        self.assertIn(b'Edit notice', self.c.get(location).data)
        editor = self.c.get(edit)
        self.assertEqual(editor.headers['Cache-Control'], 'no-store')
        for old in (b'value="Sports Day"', b'value="25.75"', b'<details open>', b'Pay at the office.'):
            self.assertIn(old, editor.data)
        target = self.scope(location)
        preview = self.preview(target)
        tomorrow = (school_today() + timedelta(days=1)).isoformat()
        data = dict(version=edit_version(editor), title='School Day <2027>', message='نئی ہدایات',
                    month=original['month'], due=tomorrow, head=['School Day fee', 'Booklet'], amount=['1200', '25.75'])
        missing_csrf = self.c.post(edit,data=data)
        self.assertEqual(missing_csrf.status_code, 400)
        invalid = self.post(edit,data | {'amount':['0','25.75']})
        self.assertEqual(invalid.status_code,422)
        self.assertIn(b'School Day &lt;2027&gt;', invalid.data)
        self.assertIn(b'Sports Day', self.c.get(location).data)
        saved = self.post(edit,data)
        self.assertEqual((saved.status_code,saved.location),(303,location))
        stale = self.post(edit,data | {'title':'Overwritten by stale edit'})
        self.assertEqual(stale.status_code,409)
        self.assertIn(b'School Day &lt;2027&gt;', stale.data)
        self.assertEqual(self.post(PATH, original).location, location)
        self.assertEqual((self.count('campaign'),self.count('notice'),self.count('charge')),(1,1,0))
        self.assertEqual(self.apply(target,approval(preview),confirm='yes').status_code,409)
        self.assertFalse(self.bill_stats())
        printed = self.post(location+'/print',dict(mode='notice',copies='2'))
        for result in (b'School Day &lt;2027&gt;',b'1,225.75',tomorrow.encode(),'نئی ہدایات'.encode()):
            self.assertIn(result,printed.data)
        fresh = self.preview(target)
        self.assertIn(b'PKR 2,451.50',fresh.data)
        self.assertEqual(self.apply(target,approval(fresh),confirm='yes').status_code,303)

    def test_assigned_notice_edit_preserves_issued_paid_and_queued_fees(self):
        for sid in (1,2):
            self.plan(sid)
        self.assertEqual(self.generate('1').status_code,302)
        location,_ = self.save()
        edit = location + '/edit'
        old_edit = edit_version(self.c.get(edit))
        target = self.scope(location)
        self.assertEqual(self.apply(target,approval(self.preview(target)),confirm='yes').status_code,303)
        self.assertEqual(self.post(edit, dict(version=old_edit,title='Stale edit')).status_code,409)
        bill_id = self.bill_stats(1)[0][0]
        charge = self.charge(int(target['notice_id']))
        payment_page = self.c.get(f'/workspace/pay?bill_id={bill_id}&student_id=1&special_fee={charge}')
        self.assertEqual(fixture.SpecialFeeTests.collect(
            self,payment_page,bill_id,charge,amount='500',idx=1).status_code,302)
        before = self.bill_stats(1)
        self.assertEqual(before[0][1:4],(50000,420000,370000))
        editor = self.c.get(edit)
        for name in (b'month',b'due',b'head',b'amount'):
            self.assertNotIn(b'name="'+name+b'"',editor.data)
        text = dict(version=edit_version(editor),title='Updated diary notice',message='Use the main office.')
        self.assertEqual(self.post(edit,text | {'head':['Changed fee'],'amount':['5']}).status_code,409)
        self.assertEqual(self.post(edit,text).status_code,303)
        self.assertEqual(self.bill_stats(1),before)
        self.assertEqual(self.tenant(lambda:self.ops['receipt'].query.count()),1)
        self.assertEqual(self.count('charge'),2)
        self.assertEqual(self.generate('2').status_code,302)
        self.assertEqual(self.bill_stats(2)[0][1:4],(0,420000,420000))
        self.assertIn(b'Updated diary notice',self.post(location+'/print',dict(mode='notice')).data)
        parent = self.parent().get('/parents/PARENT-TEST/app/notifications?sid=1')
        self.assertNotIn(b'Updated diary notice',parent.data)

    def test_old_notice_can_still_be_corrected_and_individual_voucher_cannot_use_this_editor(self):
        location,original = self.save()
        edit = location + '/edit'
        with mock.patch('special_fees.school_today',return_value=school_today()+timedelta(days=60)):
            data = original | dict(version=edit_version(self.c.get(edit)),title='Updated old notice')
            self.assertEqual(self.post(edit,data).status_code,303)
            self.assertIn(b'Updated old notice',self.c.get(location).data)
            self.assertEqual(self.preview(self.scope(location)).status_code,422)
        voucher = self.post(PATH,self.form()).location
        self.assertEqual(self.c.get(voucher+'/edit').status_code,404)
        self.assertEqual(self.post(voucher+'/edit',data).status_code,404)
        self.H['provision']('OTHER-EDITOR','Other fictional school','owner@example.invalid',self.password)
        other = self.owner('OTHER-EDITOR')
        self.assertEqual(other.get(edit).status_code,404)
        self.assertEqual(self.post(edit,data,c=other).status_code,404)


class StaffGeneralNoticeTests(TestCase):
    setUp = fixture.SpecialFeeStaffTests.setUp
    tearDown = fixture.SpecialFeeStaffTests.tearDown
    tenant = fixture.SpecialFeeStaffTests.tenant
    token = fixture.SpecialFeeStaffTests.token
    csrf = fixture.SpecialFeeStaffTests.csrf
    login = fixture.SpecialFeeStaffTests.login
    password = fixture.SpecialFeeStaffTests.password
    form = GeneralNoticeTests.form
    scope = GeneralNoticeTests.scope
    def post(self, path, data=None):
        return self.c.post(path, data={'_csrf': self.token(), **(data or {})})
    save = GeneralNoticeTests.save
    preview = GeneralNoticeTests.preview
    apply = GeneralNoticeTests.apply
    count = GeneralNoticeTests.count

    def grants(self, **grants):
        permissions = {f'fees.{key}': values for key, values in grants.items()}
        def update():
            row = db.session.get(self.Staff, self.sid)
            row.data = {**row.data, 'permissions':permissions}
        self.tenant(update)

    def test_campus_permissions_apply_on_save_preview_confirm_and_print(self):
        self.login('owner@example.invalid')
        owner_only, _ = self.save(title='Whole institute notice')
        self.grants(view=['Campus A'], create=['Campus A'], print=['Campus A'])
        self.login()
        self.assertNotIn(b'Whole institute notice',self.c.get(PATH+'?mode=notice').data)
        self.assertEqual(self.c.get(owner_only).status_code, 404)
        self.assertEqual(self.post(owner_only+'/print', dict(mode='notice')).status_code, 404)
        self.assertEqual(self.post(PATH,self.form((),action='save_notice')).status_code,403)
        self.assertEqual(self.post(PATH,self.form((),action='save_notice',notice_campus='Campus B')).status_code,403)
        location, _ = self.save(notice_campus='Campus A')
        self.assertIn(b'Campus A',self.post(location+'/print', dict(mode='notice')).data)
        self.assertEqual(self.preview(self.scope(location)).status_code, 403)
        self.assertEqual(self.preview(self.scope(location, 'campus', 'Campus B')).status_code, 403)
        # The allowed campus includes an existing bill in the notice month.
        self.tenant(lambda: setattr(self.ops['bill'].query.filter_by(student_id=1).one(),
                                    'month', school_today().strftime('%Y-%m')))
        target = self.scope(location, 'campus', 'Campus A')
        self.assertEqual(self.preview(target).status_code, 403)
        self.grants(view=['Campus A'], create=['Campus A'], print=['Campus A'], adjust=['Campus A'])
        self.login()
        preview = self.preview(target)
        self.assertEqual(preview.status_code, 200)
        self.assertIn(b'Active students in this scope</dt><dd>1', preview.data)
        self.grants(view=['Campus A'], create=['Campus A'])
        self.login()
        self.assertEqual(self.apply(target, approval(preview), confirm='yes').status_code, 403)
        self.assertEqual(self.post(location+'/print', dict(mode='notice')).status_code, 403)
        self.grants(view=['Campus A'], create=['Campus A'], print=['Campus A'], adjust=['Campus A'])
        self.login()
        preview = self.preview(target)
        self.assertEqual(self.apply(target, approval(preview), confirm='yes').status_code, 303)
        self.assertEqual(self.count('charge'),1)
        self.assertEqual(self.tenant(lambda: self.ops['bill'].query.filter_by(student_id=1).one().total),110000)
        self.assertEqual(self.tenant(lambda: self.ops['bill'].query.filter_by(student_id=2).one().total),10000)

    def test_edit_requires_update_on_same_campus_and_handles_a_transferred_pupil(self):
        self.login('owner@example.invalid')
        school,_ = self.save(title='Whole institute notice')
        a,data = self.save(notice_campus='Campus A')
        b,_ = self.save(notice_campus='Campus B')
        self.grants(view=['Campus A','Campus B'],create=['Campus A','Campus B'])
        self.login()
        self.assertNotIn(b'Edit notice',self.c.get(a).data)
        self.assertEqual(self.c.get(a+'/edit').status_code,403)
        self.grants(view=['Campus A','Campus B'],update=['Campus A'])
        self.login()
        self.assertEqual(self.c.get(school+'/edit').status_code,404)
        self.assertEqual(self.c.get(b+'/edit').status_code,404)
        version = edit_version(self.c.get(a+'/edit'))
        revised = data | dict(version=version,title='Campus A revised')
        self.assertEqual(self.post(b+'/edit',revised).status_code,404)
        self.assertEqual(self.post(a+'/edit',revised).status_code,303)
        self.login('owner@example.invalid')
        scope = self.scope(a,'campus','Campus A')
        self.assertEqual(self.apply(scope,approval(self.preview(scope)),confirm='yes').status_code,303)
        def move_student():
            details = app.extensions['record_models']['student'].query.filter_by(student_id=1).one()
            details.data = {**details.data,'campus':'Campus B'}
        self.tenant(move_student)
        self.login()
        editor = self.c.get(a+'/edit')
        self.assertIn(b'Fees have already been assigned.',editor.data)
        self.assertNotIn(b'name="amount"',editor.data)
        self.assertEqual(self.post(a+'/edit',dict(version=edit_version(editor),
                                                   title='Updated instructions',message='Office')).status_code,303)
