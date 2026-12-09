"""Validate the saved fee-head allocations, without inventing receipt amounts."""
import json


def saved_allocation(receipt, lines):
    notes = receipt.notes or ''
    if not notes.startswith('[SF-LINES]'):
        return None
    try:
        values = json.loads(notes.split('\n', 1)[0][10:])
    except (ValueError, TypeError):
        return None
    if not (
        isinstance(values, list) and len(values) <= len(lines)
        and all(isinstance(pair, list) and len(pair) == 2
                and all(type(value) is int and value >= 0 for value in pair)
                for pair in values)
        and sum(pair[0] for pair in values) == receipt.amount
        and sum(pair[1] for pair in values) == receipt.discount
    ):
        return None
    # These workflows append at the end. An earlier receipt cannot pay a
    # newer line; the original amount and stored allocation stay untouched.
    appended = lines[len(values):]
    if any(not (line.get('special_fee_charge_id') or line.get('merged_monthly_head')
                or line.get('kind') in ('late_fee', 'late_fee_forward', 'attendance_fine', 'manual_amount'))
           for line in appended):
        return None
    return values + [[0, 0] for _ in appended]


def allocation_for_payment(receipt, lines, remaining):
    explicit = saved_allocation(receipt, lines)
    if explicit is not None:
        return explicit
    # Legacy receipts had no particulars; apply in historical line order.
    # Never guess what share of a legacy receipt paid a separate voucher.
    old = receipt.amount + receipt.discount
    result = []
    for left in remaining:
        taken = min(max(left, 0), old)
        result.append([taken, 0])
        old -= taken
    return result
