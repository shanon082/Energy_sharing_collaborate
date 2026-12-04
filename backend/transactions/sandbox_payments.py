"""Currency-isolated prototype payments using the shared settlement authority."""
from datetime import timedelta
from decimal import Decimal
import uuid

from django.db import transaction
from django.utils import timezone
from django.conf import settings
from rest_framework.exceptions import ValidationError, NotFound, PermissionDenied

from backend.demo_config import test_domain, LOCAL_DEMO, require_demo, require_mtn_sandbox
from accounts.models import User
from loan.models import SandboxLoan
from loan.sandbox_service import require_sandbox, money, request_uuid, accepted_quote, owned_test_meter, verified_consumer
from meter.allocation_service import authorize_purchase_allocation
from mtn_momo.sandbox import MTNSandbox, SandboxProviderError, test_msisdn
from mtn_momo.diagnostics import diagnostic, record
from transactions.models import PaymentIntent, SandboxSettlement
from transactions.payment_settlement import PaymentSettlementError, settle_from_provider_evidence


def create_payment(owner, data):
    require_sandbox()
    currency, environment, provider = test_domain()
    from backend.ugx_authorization import enabled as authorization_enabled, POLICY
    from transactions.ugx_authorization import instruction_for, create_instruction, AUTHORIZATION, digest
    mapped = authorization_enabled()
    demo = provider == LOCAL_DEMO
    if demo:
        require_demo()
        if any(name in data for name in ("pin", "momo_pin", "mobile_money_pin")):
            raise ValidationError({"code": "NO_PIN_REQUIRED", "message": "Demo payments never require a PIN."})
    else:
        require_mtn_sandbox()
        MTNSandbox()  # fail before recording/collection when credentials are absent
    key = request_uuid(data.get("client_request_id"))
    msisdn = None if demo else test_msisdn(data.get("payer_msisdn", data.get("msisdn")))
    if 'scenario' in data or 'sandbox_scenario' in data:
        raise ValidationError({'message': 'Payment outcomes are determined by MTN from the payer number.'})
    purpose = data.get("purpose")
    if purpose not in {"PURCHASE", "LOAN_REPAYMENT"}:
        raise ValidationError({"purpose": "Use PURCHASE or LOAN_REPAYMENT."})
    if provider == 'MTN_SANDBOX' and purpose == 'PURCHASE':
        from meter.prototype_device import require_mtn_purchase_tokens
        require_mtn_purchase_tokens()
    with transaction.atomic():
        owner = User.objects.select_for_update().get(pk=owner.pk)
        verified_consumer(owner)
        prior = PaymentIntent.objects.filter(client_request_id=key).first()
        if prior:
            expected_binding = str(data.get("quote_id")) if purpose == "PURCHASE" else str(data.get("loan_id"))
            recorded_binding = str(prior.sandbox_quote_id) if purpose == "PURCHASE" else str(prior.sandbox_loan_id)
            if (prior.owner_id != owner.pk or prior.provider != provider or prior.purpose != purpose
                    or expected_binding != recorded_binding or prior.sandbox_context.get("msisdn") != msisdn
                    or (data.get("amount") is not None and money(data["amount"], "UGX" if instruction_for(prior) else prior.currency) != (instruction_for(prior).amount if instruction_for(prior) else prior.amount))
                    or (purpose == "LOAN_REPAYMENT" and money(data.get("amount"), "UGX" if instruction_for(prior) else prior.currency) != (instruction_for(prior).amount if instruction_for(prior) else prior.amount))
                    or (purpose == "PURCHASE" and data.get("terms_hash") != prior.sandbox_quote.terms_hash)):
                raise ValidationError({"code": "REQUEST_ID_CONFLICT"})
            return prior, False
        loan = None
        if purpose == "PURCHASE":
            if data.get("accept_test_terms") is not True:
                raise ValidationError({"accept_test_terms": "Accept the quoted sandbox purchase/remainder terms."})
            quote = accepted_quote(owner, data.get("quote_id"), data.get("terms_hash"), "PURCHASE")
            if provider == 'MTN_SANDBOX':
                require_mtn_purchase_tokens(quote.terms)
            if PaymentIntent.objects.filter(sandbox_quote=quote).exists():
                raise ValidationError({"code": "QUOTE_ALREADY_USED"})
            amount = quote.amount
            if data.get('amount') is not None and money(data['amount'], quote.currency) != amount:
                raise ValidationError({'amount': 'The payment amount must match the accepted quote.'})
        else:
            try:
                loan = SandboxLoan.objects.select_for_update().get(pk=uuid.UUID(str(data.get("loan_id"))), owner=owner)
            except (ValueError, SandboxLoan.DoesNotExist):
                raise NotFound("Sandbox loan not found.") from None
            # Existing debt remains payable if the original test meter is later
            # retired/reassigned. This changes debt only, never energy/devices.
            if loan.currency != currency or loan.environment != environment:
                raise ValidationError({"code": "TEST_CURRENCY_MISMATCH", "message": "Demo UGX and EUR test loans cannot repay each other."})
            if not loan.meter.sandbox_inventory:
                raise ValidationError({"loan_id": "Repayment requires an existing matching test-loan source."})
            amount = money(data.get("amount"))
            if loan.status != "DISBURSED" or loan.outstanding <= 0 or amount > loan.outstanding:
                raise ValidationError({"amount": "Repay a positive matching test amount no greater than the current test debt."})
            # Persist the accepted repayment terms just like a purchase quote.
            # Repayment amounts may be below the loan/purchase minimum.
            from loan.models import SandboxQuote
            from hashlib import sha256
            terms = {"policy": loan.terms["policy"], "purpose": purpose, "loan_id": str(loan.pk),
                     "amount": str(amount), "currency": currency, "environment": environment, "excess_policy": "Preserved for reconciliation; no automatic refund or energy."}
            if mapped:
                terms.update(authorization=AUTHORIZATION, loan_terms_hash=digest(loan.terms))
            import json
            quote = SandboxQuote.objects.create(owner=owner, meter=loan.meter, purpose=purpose, amount=amount, currency=currency, environment=environment, terms=terms,
                terms_hash=sha256(json.dumps(terms, sort_keys=True, separators=(",", ":")).encode()).hexdigest(), expires_at=timezone.now()+timedelta(minutes=15))
            if data.get("accept_test_terms") is not True:
                raise ValidationError({"accept_test_terms": "Accept the test repayment/excess terms."})
        from transactions.checkouts import payment_conflicts, ensure_checkout, SUBMISSION_PROOF
        payment_conflicts(owner, purpose=purpose, meter_id=quote.meter_id, loan_id=loan.pk if loan else None,
                          new_operation=data.get('new_operation') is True and data.get('accept_test_terms') is True)
        if mapped and amount < 100:
            raise ValidationError({'amount': 'The minimum MTN payment is UGX 100.'})
        from mtn_momo.currency_mapping import provider_msisdn
        reference = uuid.uuid4()
        now = timezone.now()
        eligible = now + timedelta(seconds=5) if demo else None
        instruction_id = uuid.uuid4() if mapped else None
        intent = PaymentIntent.objects.create(owner=owner, purpose=purpose, amount=amount, currency=currency, payer_msisdn=msisdn or "", provider=provider,
            initiated_at=now, demo_eligible_at=eligible, reconcile_after=eligible or now,
            provider_reference=reference, provider_external_id=f"sandbox-{purpose.lower()}-{reference}",
            client_request_id=key, sandbox_quote=quote, meter=quote.meter if purpose == "PURCHASE" else None,
            sandbox_loan=loan, sandbox_context={"version": 4 if mapped else 2 if demo else 1, **({"authorization_policy": POLICY, "instruction_id": str(instruction_id), "provider_payer_msisdn": provider_msisdn(msisdn, "sandbox")} if mapped else {}), "currency": currency, "environment": "MTN_SANDBOX" if mapped else environment, "purpose": purpose, "owner_id": owner.pk,
                "meter_id": quote.meter_id, "terms": quote.terms, "msisdn": msisdn, "checkout_submission_proof": SUBMISSION_PROOF}, submission_state="DEMO_PENDING" if demo else "NEW")
        if mapped:
            create_instruction(intent, quote, amount, instruction_id)
        ensure_checkout(intent)
        return intent, True


class SandboxEvidenceError(PaymentSettlementError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def validate_sandbox_evidence(intent, evidence):
    require_sandbox()
    require_mtn_sandbox(recovery=True)
    ctx = intent.sandbox_context or {}
    from mtn_momo.currency_mapping import provider_terms
    expected_amount, expected_currency, expected_payer = provider_terms(intent)
    failed = evidence.get('status') == 'FAILED'
    checks = (
        ('EVIDENCE_PROVIDER', intent.provider == 'MTN_SANDBOX' and evidence.get('provider') == 'MTN_SANDBOX'),
        ('EVIDENCE_CURRENCY', intent.currency in {'EUR', 'UGX'} and (evidence.get('currency') == expected_currency or failed and evidence.get('currency') is None)),
        ('EVIDENCE_REFERENCE', str(evidence.get('reference_id')) == str(intent.provider_reference)),
        ('EVIDENCE_EXTERNAL_ID', evidence.get('external_id') == intent.provider_external_id or failed and evidence.get('external_id') is None),
        ('EVIDENCE_SOURCE', ctx.get('purpose') == intent.purpose and ctx.get('owner_id') == intent.owner_id
         and ctx.get('currency') == intent.currency and ctx.get('environment') == 'MTN_SANDBOX'),
    )
    for code, matches in checks:
        if not matches:
            raise SandboxEvidenceError(code, 'Sandbox provider/reference/currency/purpose does not match.')
    try:
        amount = Decimal(expected_amount) if failed and evidence.get('amount') is None else Decimal(str(evidence.get("amount")))
        if not amount.is_finite() or amount != Decimal(expected_amount):
            raise ValueError
    except (ValueError, ArithmeticError):
        raise SandboxEvidenceError('EVIDENCE_AMOUNT', "Sandbox amount does not match.") from None
    if evidence.get("payer") != expected_payer and not (failed and evidence.get('payer') is None):
        raise SandboxEvidenceError('EVIDENCE_PAYER', "Sandbox payer does not match.")
    if evidence.get("status") == "SUCCESS" and (not isinstance(evidence.get("transaction_id"), str) or not evidence["transaction_id"].strip()):
        raise SandboxEvidenceError('EVIDENCE_TRANSACTION_ID', "Sandbox successful status lacks a financial transaction identity; reconcile with MTN.")
    if (not intent.sandbox_quote_id or (intent.purpose == "PURCHASE" and (not intent.meter_id or intent.sandbox_loan_id))
            or (intent.purpose == "LOAN_REPAYMENT" and (not intent.sandbox_loan_id or intent.meter_id))):
        raise SandboxEvidenceError('EVIDENCE_SOURCE', "Sandbox source binding is invalid.")
    from transactions.ugx_authorization import instruction_for, validate_instruction
    if instruction_for(intent) is not None or ctx.get('authorization_policy') is not None:
        validate_instruction(intent)
        return
    quote = intent.sandbox_quote
    if (quote.owner_id != intent.owner_id or quote.purpose != intent.purpose or quote.amount != intent.amount
            or quote.currency != "EUR" or quote.environment != "MTN_SANDBOX"
            or quote.terms.get("policy", {}).get("currency") != "EUR"
            or quote.meter_id != ctx.get("meter_id") or quote.terms != ctx.get("terms")
            or (intent.purpose == "PURCHASE" and quote.meter_id != intent.meter_id)
            or (intent.purpose == "LOAN_REPAYMENT" and quote.terms.get("loan_id") != str(intent.sandbox_loan_id))):
        raise PaymentSettlementError("Sandbox accepted terms/source binding does not match.")
    if intent.purpose == "PURCHASE":
        from loan.sandbox_service import energy_price, eur_pricing_available
        terms = quote.terms
        try:
            if not eur_pricing_available(terms["policy"]):
                raise ValueError
            units, billed, residual = energy_price(intent.amount, terms["policy"])
            if units <= 0 or (units, billed, residual) != tuple(Decimal(terms[key]) for key in ("energy_kwh", "billed", "residual")):
                raise ValueError
        except (KeyError, TypeError, ValueError, ArithmeticError):
            raise PaymentSettlementError("Frozen EUR pricing does not reproduce the purchase.") from None


def apply_sandbox_settlement(intent):
    from transactions.ugx_authorization import instruction_for, apply_business_settlement
    if instruction_for(intent) is not None or (intent.sandbox_context or {}).get('authorization_policy') is not None:
        return apply_business_settlement(intent)
    currency = "UGX" if intent.provider == LOCAL_DEMO else "EUR"
    environment = "UGX_DEMO" if intent.provider == LOCAL_DEMO else "MTN_SANDBOX"
    if intent.currency != currency:
        raise PaymentSettlementError("Test settlement currency mismatch.")
    User.objects.select_for_update().get(pk=intent.owner_id)
    ctx = intent.sandbox_context
    if intent.purpose == "PURCHASE":
        owned_test_meter(intent.owner, intent.meter_id, lock=True)
        terms = ctx["terms"]
        billed, residual = Decimal(terms["billed"]), Decimal(terms["residual"])
        if billed + residual != intent.amount or min(billed, residual) < 0:
            raise PaymentSettlementError("Sandbox purchase receipt does not conserve received test money.")
        if intent.provider == 'MTN_SANDBOX':
            from meter.prototype_device import require_mtn_purchase_tokens
            require_mtn_purchase_tokens(terms, recovery=True)
        allocation = authorize_purchase_allocation(intent, Decimal(terms["energy_kwh"]))
        if intent.provider == 'MTN_SANDBOX':
            from meter.models import EnergyKeypadToken
            if not EnergyKeypadToken.objects.filter(allocation=allocation).exists():
                raise PaymentSettlementError('Sandbox purchase token requires reconciliation.')
        SandboxSettlement.objects.create(intent=intent, currency=currency, environment=environment, received=intent.amount, billed=billed, residual=residual)
        if intent.provider == LOCAL_DEMO:
            from loan.demo_assessment import refresh_demo_purchase_contribution
            refresh_demo_purchase_contribution(intent.owner, intent.meter)
    else:
        loan = SandboxLoan.objects.select_for_update().get(pk=intent.sandbox_loan_id, owner=intent.owner)
        if loan.currency != currency or loan.environment != environment or loan.status not in {"DISBURSED", "COMPLETED"} or loan.meter_id != ctx["meter_id"]:
            raise PaymentSettlementError("Sandbox repayment loan/owner/meter does not match.")
        applied = min(intent.amount, loan.outstanding)
        SandboxSettlement.objects.create(intent=intent, currency=currency, environment=environment, received=intent.amount, applied=applied, excess=intent.amount-applied)
        if loan.outstanding == 0 and loan.status != "COMPLETED":
            loan.status = "COMPLETED"; loan.closed_at = timezone.now()
            loan.save(update_fields=["status", "closed_at"])


def reconcile_sandbox_payment(intent_id, *, status_only=False, source='worker'):
    """Lease persists across process restarts; external I/O never holds DB locks."""
    require_sandbox()
    require_mtn_sandbox(recovery=True)
    now = timezone.now()
    lease = uuid.uuid4()
    with transaction.atomic():
        intent = PaymentIntent.objects.select_for_update().get(pk=intent_id, provider="MTN_SANDBOX", currency__in=["EUR", "UGX"])
        from transactions.checkouts import expire_locked, deadline, classification
        checkout = expire_locked(intent, now)
        if checkout and checkout.initiation_cancelled_at:
            return intent, False
        from transactions.checkouts import close_unsubmitted_replacement_locked
        if close_unsubmitted_replacement_locked(intent):
            return intent, False
        if intent.status != "PENDING" or (intent.reconcile_lease_until and intent.reconcile_lease_until > now):
            return intent, False
        from transactions.reconciliation_policy import hold_for_review_locked
        if not status_only and hold_for_review_locked(intent, now):
            return intent, False
        if intent.reconcile_after > now and not status_only:
            return intent, False
        # After expiry even ambiguous NEW metadata is status-only. No new charge.
        submit = not status_only and classification(intent) == 'NEVER_SUBMITTED' and now < deadline(intent)
        if submit:
            # Pausing NEW collections must not prevent status recovery of an
            # already submitted reference. Never send a new charge while paused.
            require_mtn_sandbox()
            from mtn_momo.provenance import credential_identity
            context = dict(intent.sandbox_context or {})
            context['mtn_submission_credentials'] = credential_identity(settings.MTN_SANDBOX_CONFIG)
            intent.sandbox_context = context
        intent.reconcile_lease_id = lease; intent.reconcile_lease_until = now + timedelta(seconds=90)
        intent.reconcile_attempts += 1
        if submit:
            intent.submission_state = "SUBMITTING"
        intent.save(update_fields=["reconcile_lease_id", "reconcile_lease_until", "reconcile_attempts", "submission_state", "sandbox_context"])
    effect = False
    error = ""
    adapter = None
    def adapter_error(fallback):
        value = getattr(adapter, 'last_diagnostic', None)
        return value['code'] if isinstance(value, dict) and value.get('code') not in {None, 'NONE'} else fallback
    try:
        adapter = MTNSandbox(recovery=not submit)
        if submit:
            state = adapter.initiate(intent)
            PaymentIntent.objects.filter(pk=intent.pk, reconcile_lease_id=lease).update(submission_state=state)
            if state != 'ACCEPTED':
                error = adapter_error('MTN_SUBMISSION_UNCERTAIN')
            # Poll in a subsequent bounded run; initiation is not settlement.
        else:
            evidence = adapter.status(intent)
            intent, effect = settle_from_provider_evidence(intent.pk, evidence)
            if evidence.get("status") == "UNKNOWN":
                error = adapter_error('STATUS_UNAVAILABLE')
    except (SandboxProviderError, SandboxEvidenceError) as exc:
        error = exc.code
        if isinstance(exc, SandboxEvidenceError):
            record(intent, diagnostic('EVIDENCE_VALIDATION', http_status=200,
                                     status='SUCCESSFUL' if evidence['status'] == 'SUCCESS' else 'FAILED', code=error))
    except (PaymentSettlementError, PermissionDenied):
        error = "PROVIDER_OR_EVIDENCE_UNAVAILABLE"
        record(intent, diagnostic('SETTLEMENT_VALIDATION', code=error))
    finally:
        # Persist allowlisted observations from the actual web/job process.
        history = getattr(adapter, 'diagnostic_history', None)
        if isinstance(history, list) and history:
            import os
            with transaction.atomic():
                observed = PaymentIntent.objects.select_for_update().get(pk=intent.pk)
                if observed.reconcile_lease_id == lease:
                    context = dict(observed.sandbox_context or {})
                    diagnostics = dict(context.get('mtn_diagnostics', {}))
                    for item in history:
                        event = {**item, 'at': timezone.now().isoformat(), 'pid': os.getpid(),
                                 'source': source if source in {'web', 'scheduled', 'operator', 'worker'} else 'worker'}
                        diagnostics['last'] = event
                        if item['stage'] == 'SUBMISSION':
                            diagnostics.setdefault('submission', event)
                        if item['stage'] in {'AUTHENTICATION', 'STATUS_LOOKUP', 'SUBMISSION_VALIDATION'}:
                            diagnostics[item['stage'].lower()] = event
                    context['mtn_diagnostics'] = diagnostics
                    observed.sandbox_context = context
                    observed.save(update_fields=['sandbox_context'])
        if error and submit:
            PaymentIntent.objects.filter(pk=intent.pk, reconcile_lease_id=lease).update(submission_state="OUTCOME_UNKNOWN")
        # Pending is not an error. Keep checking it promptly; transport/evidence
        # errors back off to five minutes, not an hour. Never resubmit a reference.
        active_checkout = timezone.now() < deadline(intent)
        delay = (min(30 if active_checkout else 300, (5 if active_checkout else 30) * 2 ** min(intent.reconcile_attempts-1, 4))
                 if error else 1 if submit else min(10, 2 ** min(intent.reconcile_attempts, 3)) if active_checkout else 60)
        PaymentIntent.objects.filter(pk=intent.pk, reconcile_lease_id=lease).update(
            reconcile_lease_until=None, reconcile_lease_id=None, reconciliation_error=error,
            reconcile_after=timezone.now()+timedelta(seconds=delay))
    return PaymentIntent.objects.get(pk=intent.pk), effect


def receipt(intent):
    ledger = getattr(intent, "sandbox_settlement", None)
    allocation = getattr(intent, "energy_allocation", None)
    from transactions.checkouts import checkout_info
    result = {"id": intent.pk, "reference": str(intent.provider_reference), "client_request_id": str(intent.client_request_id), "checkout": checkout_info(intent),
        "purpose": intent.purpose, "status": intent.status, "currency": intent.currency, "environment": "UGX_DEMO" if intent.provider == LOCAL_DEMO else "MTN_SANDBOX",
        "provider": intent.provider, "label": "UGX DEMO / NO REAL MONEY" if intent.provider == LOCAL_DEMO else "EUR TEST / MTN SANDBOX",
        "demo_eligible_at": intent.demo_eligible_at.isoformat() if intent.demo_eligible_at else None, "server_time": timezone.now().isoformat(),
        "amount": str(intent.amount), "meter_id": (intent.meter_id or (intent.sandbox_context or {}).get("meter_id")),
        "loan_id": str(intent.sandbox_loan_id) if intent.sandbox_loan_id else None,
        "billed": str(ledger.billed) if ledger else None, "residual": str(ledger.residual) if ledger else None,
        "applied": str(ledger.applied) if ledger else None, "excess": str(ledger.excess) if ledger else None,
        "allocation_id": allocation.pk if allocation else None,
        "allocated_kwh": str(allocation.amount_kwh) if allocation else None, "meter_application_confirmed": False,
        "initiated_at": intent.initiated_at.isoformat(), "settled_at": intent.settled_at.isoformat() if intent.settled_at else None,
        "submission_state": intent.submission_state, "reconciliation_error": intent.reconciliation_error,
        "next_check_at": intent.reconcile_after.isoformat(), "pricing": (intent.sandbox_context or {}).get("terms", {}).get("pricing")}

    from transactions.ugx_authorization import business_receipt
    from transactions.reconciliation_policy import review_info
    result['reconciliation'] = review_info(intent)
    return business_receipt(intent, result)
