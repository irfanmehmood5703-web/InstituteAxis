"""Show prior unpaid challans on a new statement without creating another debt."""


def prior_challan_totals(Bill, month_by_student):
    if not month_by_student:
        return {}
    totals = dict.fromkeys(month_by_student, 0)
    bills = Bill.query.filter(
        Bill.student_id.in_(list(month_by_student)),
        Bill.month < max(month_by_student.values()),
    )
    for bill in bills:
        if bill.month < month_by_student[bill.student_id]:
            totals[bill.student_id] += max(0, bill.remaining)
    return totals


def through_challan(Bill, student_id, raw_bill_id):
    from special_fees import is_special_only

    if not raw_bill_id or not raw_bill_id.isascii() or not raw_bill_id.isdigit() or len(raw_bill_id) > 10:
        raise ValueError('Choose a monthly challan to pay through.')
    anchor = Bill.query.filter_by(id=int(raw_bill_id), student_id=int(student_id or 0)).first()
    if not anchor or is_special_only(anchor):
        raise ValueError('Choose a monthly challan for this student.')
    return anchor
