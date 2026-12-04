"""Exact numeric sandbox mapping, never a foreign-exchange conversion.

Business amounts remain UGX. MTN's public sandbox receives the same number in
EUR; Uganda production receives UGX. Only authenticated MTN evidence can settle.
"""
import re
from decimal import Decimal, InvalidOperation

MAPPING_POLICY = 'UGX-MTN-NUMERIC-MAP-v2'
LEGACY_POLICY = 'UGX-MTN-TEST-AUTH-v1'
SANDBOX_PHONE_ALIASES = {
    '256771234560': '46733123499',
    '256771234561': '46733123450',
    '256771234562': '46733123453',
}
OFFICIAL_TEST_NUMBERS = {'56733123453', '46733123499', *(str(n) for n in range(46733123450, 46733123465))}


def normalize_msisdn(value, *, sandbox=False):
    phone = str(value or '').strip()
    if re.fullmatch(r'07[0-9]{8}', phone):
        phone = '256' + phone[1:]
    if re.fullmatch(r'2567[0-9]{8}', phone) or sandbox and phone in OFFICIAL_TEST_NUMBERS:
        return phone
    raise ValueError('Enter 07XXXXXXXX or 2567XXXXXXXX, or a documented sandbox test number.')


def provider_msisdn(value, environment):
    phone = normalize_msisdn(value, sandbox=environment == 'sandbox')
    return SANDBOX_PHONE_ALIASES.get(phone, phone) if environment == 'sandbox' else phone


def provider_money(amount, environment):
    try:
        value = Decimal(str(amount))
        if not value.is_finite() or value <= 0 or value != value.to_integral_value() or value > 1000000:
            raise ValueError
    except (InvalidOperation, TypeError):
        raise ValueError('Use a positive whole UGX amount, at most 1,000,000.') from None
    if environment not in {'sandbox', 'mtnuganda'}:
        raise ValueError('Use sandbox or mtnuganda as the MTN target environment.')
    return format(value, '.0f'), 'EUR' if environment == 'sandbox' else 'UGX'


def provider_terms(intent):
    """Frozen historical instructions retain their original provider amount."""
    context = intent.sandbox_context or {}
    if context.get('authorization_policy') == MAPPING_POLICY:
        amount, currency = provider_money(intent.amount, 'sandbox')
        return amount, currency, context['provider_payer_msisdn']
    return str(intent.amount), intent.currency, context.get('msisdn')
