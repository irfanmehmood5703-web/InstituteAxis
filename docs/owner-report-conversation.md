# Owner App report questions

The existing **Reports → Ask for a report** page accepts a typed question or the
existing device dictation transcript. Dictation submits automatically. The
request uses the authenticated owner's institute and selected campus. No school
records, transcript, or report results are sent to a new external AI provider.

Example in one session:

1. “Aaj kitni fee aayi?” shows non-void fee receipts by payment date, not the
   selected challan month. It keeps discounts separate from cash received.
2. “Ek se aaj tak?” moves the same report to the first day of the current month
   through today's Pakistan school date.
3. “Kin kin bachon ki fee aayi?” keeps that period and shows a student list,
   with admission identifier, class, amounts, discounts and receipt counts.
   Discount-only entries are not listed as students who paid money.

An explicit campus/class, where supported, is taken only from the saved
catalogue. The finite, read-only report adapters also cover admission counts and
names, student/staff attendance entries, generated challan balances and payroll,
salary payments by payment date, and posted income/expenses. Additional existing
reports (e.g. results, exam timetable, fee audit, trial balance, messages, parent
activity) use the curated report catalogue and their existing permissions and
pages. A report-specific note explains when an answer is a current balance,
scheduled item, or posted total. No open-ended SQL or write actions are
generated, and unknown questions or unsupported exact filters do not get
invented numbers. Supported date ranges are bounded to 366 days through today.

The session retains only the report key and validated filters, not previous
question text, names or values. Follow-up filters are bound to the active
institute, owner and campus. **Start a new question** clears them. Inline lists
are paginated at 25 rows; where supported a detailed report link retains dates and
scope for the full rows. No schema migration or APK rebuild is needed to serve
this page to Owner App builds that already support its dictation bridge. Always
verify actual speech recognition on a phone after a rollout.
