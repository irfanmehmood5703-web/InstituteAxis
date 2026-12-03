"""Finance setup for payroll tests that record and reverse salary payments."""

from app import app


def create_salary_cash_account(test, client, csrf):
    base = '/workspace/finance'
    common = {'_csrf': csrf, 'version': '0'}
    response = client.post(f'{base}/periods/new', data={
        **common, 'begin': '2026-01-01', 'end': '2026-12-31', 'closed': '0',
    })
    test.assertEqual(response.status_code, 302)
    response = client.post(f'{base}/groups/new', data={
        **common, 'name': 'Current Assets', 'account_class': 'Assets', 'active': '1',
    })
    test.assertEqual(response.status_code, 302)
    models = app.extensions['finance_models']
    group = models['group'].query.filter_by(name='Current Assets').one()
    response = client.post(f'{base}/accounts/new', data={
        **common, 'name': 'Cash in Hand', 'group_id': str(group.id), 'inactive': '0',
    })
    test.assertEqual(response.status_code, 302)
    return models['account'].query.filter_by(name='Cash in Hand').one()
