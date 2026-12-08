"""Inline help for workspace screens and the owner, teacher and parent portals."""
from how_to_content import guide

PAGES = {}


def pages(names, summary, *steps, note=''):
    for name in names.split():
        PAGES[name] = guide(summary, *steps, note=note)


pages('institute_setup', 'Set up your school, one step at a time.',
      'Save the school identity and add at least one active campus.',
      'Add classes, sections, groups, academic sessions and fee plan names in Admission choices. Save the current academic year and session.',
      'Map the classes, sections, groups, session and fee plans offered at each campus. If classes share the same settings, tick them together.',
      'Configure fee heads, then save the fee amounts for each mapped campus, class and fee plan.',
      'Review each checklist item. Select Complete reviewed institute setup once all checks are ready. Open the admission form to verify the choices before importing pupils.')
pages('record_settings', 'Manage the choices shown in school forms.',
      'Choose the category you want to edit. For a subject, choose the class if the form asks for it.',
      'Enter a distinct option name and save. Verify it under the matching category.',
      'When setting up admissions, return to School & Campuses Settings to map these choices. An academic session in use cannot be deleted.')
pages('fee_heads', 'Define the charges available on a fee schedule.',
      'Choose a saved fee head or add a new one.', 'Set when the fee applies, such as monthly, selected months or first bill.',
      'Save the head, then open Fee schedules to set its actual amount for a campus, class and plan.')
pages('fee_schedules', 'Set actual fee amounts for every campus, class and plan.',
      'Choose the campuses and classes, then select or enter the plan name used in Class Mapping.',
      'Add the fee heads you need and enter the amount for each. Review allowed amounts, the due day and any first-bill or month rules.',
      'Preview the schedule and save the selected scope. Existing student snapshots and issued challans keep their saved figures.')
pages('operation_error reference_pending', 'Resolve the issue shown on this screen.',
      'Read the message for the field, permission or dependency that needs attention.',
      'Return to the original form, reload it if the record changed, and correct the listed issue.',
      'Before trying a payment or bulk action again, check its history to see whether it was already recorded.')
pages('record_form', 'Create or update the selected school record.',
      'Complete the required details. For an admission, choose the campus before setting the class, section, group and session.',
      'Review the record status and contact details, then save. If a dropdown is empty, check the school catalog and class mapping.',
      'Open the saved record to verify the changes. A waiting student may need approval before becoming active.')
pages('record_detail student_360 family_summary', 'Inspect an existing record and its linked school activity.',
      'Check the student, family or staff identity and campus before using an action.',
      'Open the relevant section for admissions, attendance, fees or associated records.',
      'Use Edit or the linked source module for a permitted correction. Reopen the record to confirm the result.')
pages('record_salary_handoff salary_plans salary_plan_list salary_plan_table salary_print',
      'Review a staff member’s salary plan or saved salary figures.',
      'Check the employee, campus, effective month and salary status.',
      'Review earnings, allowances and deductions. Save the applicable plan or use the available approval action.',
      'Generate the salary for the correct month before paying or printing it. Review the saved breakdown before sharing a copy.')
pages('pay batch_payment installment', 'Record or review payment against the correct fee bill.',
      'Verify the student, month and remaining balance. For a batch, review every selected bill.',
      'Enter the date, amount, authorised concession and receiving account where applicable.',
      'Save and check Payment History before attempting another submission or printing the receipt.')
pages('challan_amounts challan_amount_preview challan_amount_history', 'Review changes to issued challan amounts.',
      'Choose the issued challans and fee head. Enter the intended adjustment and confirm the selected scope.',
      'Compare old and new amounts in the preview before applying changes.',
      'Use History to trace previous adjustments and verify balances before receiving payment.')
pages('challan_sheet challan_print challan_branding_preview client_receipt', 'Verify a fee document before downloading or printing.',
      'Match the student or account reference and the month or payment date to the intended record.',
      'Check amounts and page settings. Use the displayed print control or your browser’s Print command.',
      'If a figure is incorrect, open the original fee record and confirm any permitted correction before printing again.')
pages('generate_fees student_fee_plan_generate student_fee_plan_edit student_fee_plan_view',
      'Prepare a fee plan or challan for the selected student scope.',
      'Check the campus, class, students and effective or billing month.',
      'Review the saved fee heads, amounts and any discounts before proceeding.',
      'After saving or generating, open the saved plan or issued challan to confirm the expected lines and amounts.')
pages('fee_ledger_settings fee_ledger_reconcile', 'Set or verify how fees and receipts are reflected in Finance.',
      'Check the relevant campus, accounting period and receiving account.',
      'Review the fee-to-account settings or compare the displayed fee totals with their linked posted entries.',
      'Investigate differences in the original receipt or journal history before making any correction.')
pages('fee_reminders late_fee_policy late_fee_preview late_fee_select late_fee_simulator fine_automation fine_queue fine_queue_review attendance_fine_assess attendance_fine_policy attendance_fine_review',
      'Review charges or reminders before applying them to school records.',
      'Choose the campus, date or billing period, then verify the fee head and active policy.',
      'Review the preview or pending list. Confirm the students, reason and amounts before approving or applying charges.',
      'Open the relevant student bill or fine history to check what was saved.')
pages('student_import student_import_review student_import_done migration_payment_detail migration_payment_history migration_reconciliation legacy_data consumer_backfill',
      'Review migrated school data and its application status.',
      'For a new import, start in Student Migration Center and choose Unpaid Fees or Paid Fees. Use its matching template.',
      'Review row errors, matching admission numbers, scope and amounts before applying. For a completed import, open the saved batch or reconciliation details first.',
      'Confirm the imported totals and student records. Use the available undo or correction action for that specific batch if required.')
pages('admission_capacity admission_approvals admission_filters admissions',
      'Review enrolment and manage admissions by campus, class and session.',
      'Choose the campus, class and academic session before checking capacity or filtering admissions.',
      'Check the number of available seats and review waiting students before allowing or refusing an admission.',
      'After saving, use the status filter to verify the change.')
pages('attendance_scanner qr_attendance face_scans face_gates attendance_device_key geo_devices geo_attendance geo_self',
      'Review attendance captured through a registered device.',
      'Check the campus, registered gate or device, and the intended check-in or check-out direction.',
      'Follow the device setup or scanning prompts on this screen. Treat device keys as private and share them only with the authorised device operator.',
      'Review the saved attendance record for the date before trying to mark it again.')
pages('attendance take_attendance student_attendance_grid monthly_staff_attendance monthly_staff_roster staff_attendance_grid staff_copy_grid staff_my_grids',
      'Review or mark attendance in the selected roster.',
      'Select the correct campus, class or staff roster and date or month.',
      'Review existing marks, then enter the status for each visible person you are authorised to update.',
      'Save once and check the confirmation and the report for that same date. Unmarked entries need separate review.')
pages('holiday_calendar payroll_calendar payroll_policy shift_assignments attendance_settings_links attendance_acronyms attendance_alerts',
      'Configure the school rules used by attendance or payroll.',
      'Choose the applicable campus, employee group or date range.',
      'Review working days, shifts, attendance status rules or enabled alerts shown here before changing them.',
      'Save the settings and verify the affected period in attendance or payroll before generating salaries.')
pages('payroll hrm hrm_salary_detail hrm_salary_reports staff_payment_requests',
      'Manage staff pay for the selected employee and month.',
      'Check the active salary plan, effective month, attendance and deductions.',
      'Review the generated figures and relevant approvals before payment or posting.',
      'Open the salary details or report to confirm the status and amounts before printing.')
pages('staff_directory staff_editor staff_roles staff_my_password user_log_detail user_logging',
      'Manage or review a school user account and its authorised activity.',
      'Find the intended employee or account and verify the campus.',
      'Review the role and granted access before saving changes, or use the visible filters to inspect account activity.',
      'Ask the user to verify access through their own account. Keep sign-in links and passwords private.')
pages('finance_editor finance_view finance_list finance_chart ledger_setup general_ledger ledger_entry ledger_report ledger_voucher journal_inquiry',
      'Use the Finance workspace to configure accounts or review posted transactions.',
      'Verify the account, group, campus and date range before entering or filtering records.',
      'For a new voucher, review accounts, amounts and balance before posting. For an existing voucher, open the source entries and related references.',
      'Use the authorised reversal or correction workflow for a posted mistake and check the updated ledger.')
pages('cash_report daily_profit daily_snapshots snapshot_detail fee_audit voided_challans shareholder_form shareholder_history shareholder_movement shareholder_reversal shareholder_transactions shareholders',
      'Review financial activity and the entries behind the totals.',
      'Set the date, campus and account or shareholder filters that apply.',
      'Open the source transaction or snapshot before comparing balances. For a new movement or reversal, check the amount, account and reference before saving.',
      'Verify that the status and balances reflect the saved action before printing or exporting.')
pages('requisition_mine requisition_approvals requisition_detail requisition_payment requisition_posting requisition_reports requisition_settings',
      'Follow the requisition from request to approval, payment and posting.',
      'Find the request by campus, requester or reference and inspect its current status.',
      'Review the supporting bill and approved amount before using the next action available to your role.',
      'Verify payments, returns and posted entries separately in the requisition details or report.')
pages('exams examination exam_results date_sheet_edit date_sheet_students date_sheet_print award_from_date_sheet marks weighted_results rolls rolls_linked roll_linked_print roll_print',
      'Prepare or review an exam using the correct class and session.',
      'Confirm the campus, class, academic session and exam or test type.',
      'Check the date sheet, assigned subjects, roster and marks appropriate to this stage. Review changes before saving or issuing a document.',
      'Preview the saved result or printable list and verify what is published before sharing it with families.')
pages('certificate_manager certificate_manager_editor certificate_manager_view certificate_editor certificate_preview certificate_campus certificate_print student_qr_print teacher_qr',
      'Prepare school documents or review a printable QR sheet.',
      'Confirm the campus and intended person or group. Where offered, choose the appropriate layout or template.',
      'Preview the names, reference and required details before issuing or printing.',
      'For an issued document, reopen its saved record or logs to reprint the same copy.')
pages('app_links mobile_entry', 'Install the correct InstituteAxis app for this school and role.',
      'Confirm the school name and choose the app that matches the person’s role.',
      'Download the latest available Android build from the school’s App Links and open it on that phone.',
      'For sign-in or device registration, use credentials issued by the school. Do not share private connection keys.')
pages('sms_gateway sms_key sms_release sms_report message_log message_report messages',
      'Prepare, send or track school communications.',
      'Verify the campus, recipients and the message before approval or release.',
      'For school SIM messages, connect the registered phone in the SMS App, select the SIM and use Auto-send or the manual tools.',
      'Check the outbox or report for submission status. If the result is uncertain, verify it before attempting another send.')
pages('internal_messages message_settings support support_whatsapp_link whatsapp_manager whatsapp_remote_history whatsapp_service notifications_page',
      'Manage institute communication and review its status.',
      'Choose the recipient, conversation or school channel available to your account.',
      'Review message content, attachments and destination before sending, or the selected provider before saving settings.',
      'Open the conversation, status or history to confirm the action. Keep passwords and integration keys private.')
pages('ptm ptm_event_form ptm_group_form ptm_group_list',
      'Plan and manage parent–teacher meetings.',
      'Choose the campus and meeting date and review the relevant classes and groups.',
      'Check the meeting details, participants or slots before saving or publishing.',
      'Reopen the meeting to verify availability, attendance or saved follow-up.')
pages('parents parent_login_settings parent_secret family_picker parent_rate_limit',
      'Manage parent access or choose the correct child.',
      'Confirm the school, family and child before changing access or sharing an invitation.',
      'Use the login or invitation issued by the school. If a one-time link or code expired, ask the school to issue a fresh one.',
      'Check the displayed family connection or activity after sign-in. Keep private codes within the intended family.')
pages('reports attendance_report widget_center widget_report dashboard_pending student_360_list fee_increment_preview fee_increments yearly_fee_add yearly_fees increment_sheet',
      'Read the selected report or review proposed changes for its scope.',
      'Set the required dates, campus or class.',
      'Check the filtered rows and open source details for any amount or count that needs verifying.',
      'Use the available preview, save or export action only after confirming the scope and totals.')
pages('how_to how_to_article assistant_page assistant_settings',
      'Find instructions for InstituteAxis.',
      'Search using the option’s name or choose a category.',
      'Open a guide and follow its steps in your own school workspace.',
      'If a menu option is missing, check whether your account has access to that option.')
pages('identity identity:institute identity:login identity:forgot vendor_login teacher_auth_form teacher_signin',
      'Sign in with the correct school and account.',
      'Use the institute code and account details issued by your school or InstituteAxis provider.',
      'When signing in from an invitation, open the latest link on the device that will use the app.',
      'If access fails or your link expired, check the school code and ask the school office or account administrator for help.')
pages('landing', 'Open InstituteAxis for your school.',
      'Choose Sign in and enter the Institute Code supplied by the school.',
      'Use the account or invitation issued for your role. Parents and teachers can also use their school’s own app link.')

pages('owner_app:home owner_app:widgets', 'Use the owner dashboard to monitor your school.',
      'Choose the campus at the top. All campuses combines the sites available to your account.',
      'Open a summary to see its details. Use Choose Home widgets to select the summaries shown on Home.',
      'Refresh for recent changes, and check the date and campus before comparing totals.')
pages('owner_app:reports owner_app:report owner_app:ask-reports', 'Open a saved school report or ask for a summary.',
      'Choose a campus and open the report card you need, or select Ask for a report.',
      'Speak or type in Urdu, Roman Urdu or English. Ask for names or a different date next, or start a new question to clear the previous filters.',
      'Check the date or reporting period next to the total. Open the detailed report to see the underlying records.')
pages('owner_app:approvals owner_app:leave-review', 'Review pending requests within the selected campus.',
      'Open a request and read its details and current status.',
      'Confirm the decision and add a reason where requested.',
      'Check the updated status before acting on the same request again.')
pages('owner_app:connect owner_app:notifications owner_app:reminders owner_app:activity owner_app:tool',
      'Use the owner tools for the selected campus.',
      'Check the campus or dates, then open the relevant notice, reminder, activity item or tool.',
      'Use the action displayed on that screen. After saving a reminder or marking a notice, revisit the list to confirm the change.')
pages('teacher_app:home teacher_app:classes teacher_app:subjects teacher_app:timetable teacher_app:lecture_delivery',
      'Find your assigned classes and daily teaching work.',
      'From Home or Classes, choose your assigned class and subject. Open Timetable to see periods for the selected day.',
      'For lecture delivery, open the planned period and check the class, subject and date before recording its status.',
      'Review the saved status on the class or timetable screen after submitting.')
pages('teacher_app:attendance teacher_app:absentees teacher_app:self teacher_app:staff_attendance teacher_app:salary',
      'Check attendance or payroll information available to your teacher account.',
      'Select the class and date for student attendance or the month for your own records.',
      'When marking is available, review the student statuses and save them for that date.',
      'Use the attendance or salary summary to review saved figures. Contact the school for a correction if editing is unavailable.')
pages('teacher_app:class_exams teacher_app:class_marks teacher_app:exams teacher_app:marks teacher_app:create_exam',
      'Manage exams or marks for your assigned class and subject.',
      'Open the class, select the exam or award list, and confirm the subject and date.',
      'When creating an exam, review the exam type and marks settings. When recording results, enter the marks or attendance status for each student.',
      'Save and reopen the list to verify the marks before sharing any results.')
pages('teacher_app:diary teacher_app:diaries teacher_app:materials',
      'Share class diary entries and study material.',
      'Choose your assigned class and subject first.',
      'Enter the date, title and content. Add an attachment or link where the form provides that option.',
      'Review and save, then check the list for the correct class and date.')
pages('teacher_app:notice_board teacher_app:notifications teacher_app:meetings teacher_app:profile teacher_app:requests teacher_app:leaves teacher_app:reminders teacher_app:defaulters teacher_app:fee_access_denied teacher_app:settings teacher_app:error',
      'Use the tools enabled for your teacher account.',
      'Open the item or select the dates shown on this screen to see the current school information.',
      'For a request, fill in the required information, submit, and check its status. Follow up with the school office if access or a correction is needed.')
pages('parent_app:home parent_dashboard parent_portal', 'Use your family’s school account.',
      'Choose the child whose information you want to see.',
      'Open the relevant school update or app section. Check the child and date at the top before reading any totals.',
      'If you need a login or a missing child added, contact the school office.')
pages('parent_app:fees', 'Check fees and print a saved challan.',
      'Select your child and review each billing month and its balance.',
      'Open the available challan or receipt to check the saved amount and payment status.',
      'If a payment is missing, send its receipt reference to the school office for review.')
pages('parent_app:academics parent_app:assignments parent_app:results parent_app:rollslip',
      'View your child’s schoolwork or published exam information.',
      'Choose your child and open the relevant assignment, result or exam item.',
      'Check the subject, date, marks or instructions. Use Print or Download when available.',
      'If an item is missing, check with the class teacher whether it has been published.')
pages('parent_app:attendance parent_app:leave', 'Review attendance and request leave for your child.',
      'Choose the child and date or month to review recorded attendance.',
      'For a leave request, enter the dates and reason, then submit it to the school.',
      'Check the request status. Contact the school office if a recorded absence needs correcting.')
pages('parent_app:connect parent_app:notifications parent_app:ptm parent_app:profile parent_app:contact parent_app:complaints',
      'Find school contact details, updates and parent services.',
      'Choose your child and open the relevant message, meeting, contact or profile section.',
      'Use the details shown for the intended campus. If submitting a request, review it first and check its status after sending.')

pages('approvals', 'Review requests waiting for a school decision.',
      'Choose the request type and status, then open a request to see the school, employee or student it concerns.',
      'Check the details and approval authority before selecting an available decision. Enter a reason when the form asks for it.',
      'Return to the status list to verify the decision.')
pages('automatic_reports timetable_edit lecture_delivery', 'Manage the timetable, scheduled work or lecture delivery.',
      'Choose the campus and date or class, then review the planned periods for the selected scope.',
      'Check the teacher, time and subject before changing a timetable. To record delivery, open the planned period rather than creating a second one.',
      'Save and reopen the period or report to verify the status.')
pages('certificates challan_branding employee_template_print', 'Configure or print the document shown on this page.',
      'Choose the template, campus and selected records as applicable.',
      'Review the displayed identity, print layout and reference details before issuing the document.',
      'Save template changes before using them on a new document. Reprint an issued document from its saved copy.')
pages('client_subscription', 'Review your institute’s subscription details.',
      'Check the school identity, subscription state and billing dates displayed.',
      'Open the listed invoice or receipt if you need payment history.',
      'Use the support link for a billing or account issue that requires the provider.')
pages('discount_types fee_schedule_preview', 'Review how student fees will be charged or discounted.',
      'Check the campus, class and plan or choose the discount label you want to manage.',
      'On a preview, confirm the selected heads, timing and amounts. When editing a discount type, check its name and active state before saving.',
      'Return to the student fee plan or challan to verify the rule was applied to the intended record.')
pages('fees history student_fee_plan_list', 'Find the correct fee bill, plan or receipt.',
      'Filter by the student, campus, month or date as applicable.',
      'Compare the bill or receipt reference, charges, discounts and outstanding balance.',
      'Open the relevant action to pay, print or inspect a record. Check history before repeating any payment.')
pages('general_portal', 'Open the correct general school service.',
      'Choose Library, Leaves or Feedback where available.',
      'Apply the filters shown, then select the record or request you want to make or review.',
      'Check the record’s status after submitting an action.')
pages('parent_study_admin student_extras', 'Manage notices and learning materials families can see.',
      'Choose the campus, class and date for the item.',
      'Enter or review the post, attachment and visibility settings before saving.',
      'Open the matching class list to verify that the item is available in the intended scope.')
pages('readiness', 'Review the system checks for this school workspace.',
      'Read each check and its current status before entering operational records.',
      'Open the linked configuration page for any action required.',
      'Return here after changes to verify the checks again.')
pages('record_list', 'Find the school record you want to review.',
      'Filter by name, identifier, campus or status as available.',
      'Open the matching record before editing. Use the add action only when the person is not already registered.',
      'Review the result after saving and export only the records in the intended filter.')
pages('roll_numbers', 'Set the numbering series used by admission and exam records.',
      'Choose the series and check the scope, pattern and next number shown.',
      'Review the preview and save the settings for that scope.',
      'Verify the number on the next applicable record to check the pattern.')
pages('school_settings settings teacher_app_settings', 'Manage the school settings shown in this section.',
      'Open the relevant tab and check the campus or module it applies to.',
      'Review existing values and change only the options you need. Save each form separately.',
      'Open the related admissions, exam, teacher or staff screen to confirm how the saved settings appear.')
pages('class_cover', 'Assign cover for a scheduled class period.',
      'Choose the date and review which periods need a substitute.',
      'Select an available teacher, confirm the class and period, and save the cover.',
      'Check the saved assignment and remove it if coverage changes.')
pages('student_follow_up', 'Track follow-up for absent students.',
      'Filter the open cases and confirm the absence dates for the intended student.',
      'Record the call outcome and add a follow-up date if another call is needed.',
      'Check the saved status and use the full list to review completed cases.')
pages('vendor_schools', 'Review institute accounts from the provider portal.',
      'Use the institute code or school name to identify the intended account.',
      'Confirm the displayed account and status before acting on it.',
      'Reopen the account to check the saved status. Keep account and invitation details private.')

pages('parent_app:student parent_app:overview', 'Read the selected child’s school summary.',
      'Check the child shown at the top and switch children if needed.',
      'Use the attendance, fee and class shortcuts to open the underlying details for that child.',
      'Contact your school office if information is missing or assigned to the wrong child.')
pages('parent_portal:login parent_portal:enter', 'Sign in to the parent portal.',
      'Use the current access code or invitation issued for this family by the school.',
      'Check the school and family details, then submit your code.',
      'If the code is rejected or expired, contact the school office to receive a new invitation.')
pages('parent_portal:blocked', 'Check access for this child or service.',
      'Verify that you signed in under the correct family and selected the correct child.',
      'Contact the school office to ask whether this service is enabled for the child’s campus and class.')
