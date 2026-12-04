"""UGX instruction support inside the existing MTN settlement transaction.

No provider I/O, FX conversion, independent payment pipeline or credit balance.
"""
import json
from decimal import Decimal
from hashlib import sha256
from backend.ugx_authorization import POLICY, PROVIDER_AMOUNT, require_recovery_profile
from mtn_momo.currency_mapping import LEGACY_POLICY, MAPPING_POLICY, provider_terms
from transactions.payment_settlement import PaymentSettlementError
from transactions.sandbox_models import SandboxUGXInstruction, SandboxUGXSettlement

LEGACY_AUTHORIZATION = {'policy': LEGACY_POLICY, 'provider': 'MTN_SANDBOX', 'currency': 'EUR', 'amount': '1.00', 'no_real_money': True}
AUTHORIZATION = {'policy': POLICY, 'provider': 'MTN_SANDBOX', 'currency': 'EUR', 'amount_mode': 'SAME_NUMERIC_AMOUNT', 'business_currency': 'UGX', 'no_real_money': True}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def binding(intent, quote, amount):
    policy = (intent.sandbox_context or {}).get('authorization_policy', POLICY)
    snapshot = {'policy': policy, 'intent_id': intent.pk, 'reference': str(intent.provider_reference),
        'external_id': intent.provider_external_id, 'request_id': str(intent.client_request_id),
        'owner_id': intent.owner_id, 'meter_id': quote.meter_id, 'purpose': intent.purpose,
        'loan_id': str(intent.sandbox_loan_id) if intent.sandbox_loan_id else None,
        'amount': str(amount.quantize(Decimal('1'))), 'currency': 'UGX', 'environment': 'UGX_DEMO',
        'quote_id': str(quote.pk), 'terms_hash': quote.terms_hash, 'terms': quote.terms,
        'provider_authorization': LEGACY_AUTHORIZATION if policy == LEGACY_POLICY else AUTHORIZATION}
    if policy == MAPPING_POLICY:
        amount_text, currency, payer = provider_terms(intent)
        snapshot.update(payer_msisdn=intent.payer_msisdn, provider_request={'amount': amount_text, 'currency': currency, 'payer_msisdn': payer})
    return snapshot


def create_instruction(intent, quote, amount, instruction_id):
    snapshot = binding(intent, quote, amount)
    return SandboxUGXInstruction.objects.create(id=instruction_id, intent=intent, quote=quote,
        owner_id=intent.owner_id, meter_id=quote.meter_id, loan_id=intent.sandbox_loan_id,
        amount=amount, purpose=intent.purpose, policy_version=snapshot['policy'], snapshot=snapshot, snapshot_hash=digest(snapshot))


def instruction_for(intent):
    return getattr(intent, 'ugx_instruction', None)


def validate_instruction(intent):
    require_recovery_profile()
    instruction = instruction_for(intent)
    ctx = intent.sandbox_context or {}
    if instruction is None:
        raise PaymentSettlementError('Missing immutable UGX instruction; reconciliation required.')
    quote = instruction.quote
    legacy = instruction.policy_version == LEGACY_POLICY
    expected_currency = 'EUR' if legacy else 'UGX'
    expected_amount = PROVIDER_AMOUNT if legacy else instruction.amount
    if (intent.provider != 'MTN_SANDBOX' or intent.currency != expected_currency or intent.amount != expected_amount
            or instruction.policy_version not in {LEGACY_POLICY, MAPPING_POLICY} or instruction.currency != 'UGX' or instruction.environment != 'UGX_DEMO'
            or instruction.owner_id != intent.owner_id or instruction.purpose != intent.purpose
            or instruction.loan_id != intent.sandbox_loan_id or instruction.quote_id != intent.sandbox_quote_id
            or instruction.meter_id != quote.meter_id or quote.owner_id != intent.owner_id
            or quote.purpose != intent.purpose or quote.amount != instruction.amount
            or (quote.currency, quote.environment) != ('UGX', 'UGX_DEMO')
            or quote.terms != ctx.get('terms') or digest(quote.terms) != quote.terms_hash
            or ctx.get('authorization_policy') != instruction.policy_version or ctx.get('instruction_id') != str(instruction.pk)
            or instruction.snapshot != binding(intent, quote, instruction.amount)
            or digest(instruction.snapshot) != instruction.snapshot_hash):
        raise PaymentSettlementError('UGX test instruction/source binding does not match.')
    if not legacy and intent.payer_msisdn != ctx.get('msisdn'):
        raise PaymentSettlementError('Sandbox payer mapping does not match its immutable source.')
    if intent.purpose == 'PURCHASE':
        from loan.demo_tariffs import validate_frozen_pricing
        if (intent.meter_id != instruction.meter_id or intent.sandbox_loan_id
                or quote.terms.get('energy_environment') != 'SANDBOX'
                or quote.terms.get('policy', {}).get('authorization') not in (AUTHORIZATION, LEGACY_AUTHORIZATION)):
            raise PaymentSettlementError('UGX purchase authorization domain does not match.')
        try:
            valid = validate_frozen_pricing(instruction.amount, quote.terms)
        except (KeyError, TypeError, ValueError, ArithmeticError):
            valid = False
        if not valid:
            raise PaymentSettlementError('Frozen UGX pricing does not reproduce the purchase.')
    elif intent.purpose == 'LOAN_REPAYMENT':
        loan = instruction.loan
        if (intent.meter_id or loan is None or loan.owner_id != intent.owner_id or loan.meter_id != instruction.meter_id
                or (loan.currency, loan.environment) != ('UGX', 'UGX_DEMO')
                or quote.terms.get('loan_id') != str(loan.pk) or quote.terms.get('authorization') not in (AUTHORIZATION, LEGACY_AUTHORIZATION)
                or quote.terms.get('loan_terms_hash') != digest(loan.terms)):
            raise PaymentSettlementError('UGX repayment debt/authorization domain does not match.')
    else:
        raise PaymentSettlementError('Unsupported UGX test purpose.')
    return instruction


def apply_business_settlement(intent):
    from django.utils import timezone
    from accounts.models import User
    from loan.models import SandboxLoan
    from loan.sandbox_service import owned_test_meter
    from meter.allocation_service import authorize_purchase_allocation
    from meter.prototype_device import require_mtn_purchase_tokens
    from transactions.models import SandboxSettlement
    instruction = validate_instruction(intent)
    User.objects.select_for_update().get(pk=intent.owner_id)
    # Canonical amounts use UGX for v2; historical EUR evidence remains unchanged.
    legacy = instruction.policy_version == LEGACY_POLICY
    SandboxSettlement.objects.create(intent=intent, currency=intent.currency, environment='MTN_SANDBOX' if legacy else 'UGX_DEMO',
        received=intent.amount, residual=intent.amount)
    from transactions.checkouts import ensure_checkout
    from transactions.models import SandboxCheckout
    checkout = ensure_checkout(intent)
    root = SandboxCheckout.objects.select_for_update().get(pk=checkout.root_id or checkout.pk)
    if checkout.root_id:
        original = validate_instruction(root.intent)
        if (original.owner_id, original.meter_id, original.loan_id, original.purpose, original.amount, original.quote.terms) != (
                instruction.owner_id, instruction.meter_id, instruction.loan_id, instruction.purpose, instruction.amount, instruction.quote.terms):
            raise PaymentSettlementError('Replacement does not match the frozen business operation.')
    if root.fulfilled_by_id:
        # Preserve every successful EUR authorization, but only one UGX effect.
        # No duplicate business settlement, allocation, token or debt reduction.
        return False
    root.fulfilled_by = intent
    root.save(update_fields=['fulfilled_by'])
    if intent.purpose == 'PURCHASE':
        owned_test_meter(intent.owner, instruction.meter_id, lock=True)
        terms = instruction.quote.terms
        require_mtn_purchase_tokens(terms, recovery=True)
        SandboxUGXSettlement.objects.create(instruction=instruction, authorized=instruction.amount,
            billed=Decimal(terms['billed']), residual=Decimal(terms['residual']))
        authorize_purchase_allocation(intent, Decimal(terms['energy_kwh']))
        from loan.demo_assessment import refresh_demo_purchase_contribution
        refresh_demo_purchase_contribution(intent.owner, instruction.meter)
    else:
        loan = SandboxLoan.objects.select_for_update().get(pk=instruction.loan_id, owner=intent.owner)
        if loan.status not in {'DISBURSED', 'COMPLETED'}:
            raise PaymentSettlementError('UGX prototype loan is not repayable.')
        applied = min(instruction.amount, loan.outstanding)
        SandboxUGXSettlement.objects.create(instruction=instruction, authorized=instruction.amount,
            applied=applied, excess=instruction.amount-applied)
        if loan.outstanding == 0 and loan.status != 'COMPLETED':
            loan.status = 'COMPLETED'; loan.closed_at = timezone.now()
            loan.save(update_fields=['status', 'closed_at'])


def purchase_source_valid(intent, allocation):
    """Same source proof used for token issuance and commissioned device redemption."""
    try:
        instruction = validate_instruction(intent)
        effect = instruction.business_settlement
        provider = intent.sandbox_settlement
        return (intent.status == 'SETTLED' and intent.purpose == 'PURCHASE'
            and effect.authorized == instruction.amount and effect.billed + effect.residual == instruction.amount
            and provider.currency == intent.currency and provider.received == intent.amount and provider.residual == intent.amount
            and allocation.owner_id == instruction.owner_id and allocation.meter_id == instruction.meter_id
            and allocation.accounting_environment == 'SANDBOX'
            and allocation.amount_kwh == Decimal(instruction.quote.terms['energy_kwh']))
    except (PaymentSettlementError, AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
        return False


def business_receipt(intent, base):
    instruction = instruction_for(intent)
    if instruction is None:
        return base
    effect = getattr(instruction, 'business_settlement', None)
    provider_amount, provider_currency, _ = provider_terms(intent)
    base['provider_receipt'] = {'reference': str(intent.provider_reference), 'external_id': intent.provider_external_id,
        'transaction_id': intent.provider_transaction_id or None, 'amount': provider_amount, 'currency': provider_currency,
        'environment': 'MTN_SANDBOX', 'status': intent.status, 'purpose': 'TEST_AUTHORIZATION' if instruction.policy_version == LEGACY_POLICY else 'SANDBOX_COLLECTION', 'no_real_money': True}
    base.update(currency='UGX', environment='UGX_DEMO', label='UGX TEST / NO REAL MONEY',
        amount=str(instruction.amount.quantize(Decimal('1'))), instruction_id=str(instruction.pk), authorization_policy=instruction.policy_version,
        billed=str(effect.billed) if effect else None, residual=str(effect.residual) if effect else None,
        applied=str(effect.applied) if effect else None, excess=str(effect.excess) if effect else None)
    return base
