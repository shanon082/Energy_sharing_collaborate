"""Shared sandbox application/pricing authority, independent of real UGX lending."""
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_EVEN
from hashlib import sha256
import json
import uuid

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError, PermissionDenied, NotFound

from accounts.models import User
from admin.models import AuditLog
from backend.sandbox_config import sandbox_configuration
from backend.demo_config import demo_configuration, test_domain, provider_mode, LOCAL_DEMO
from loan.models import LoanApplication, SandboxLoan, SandboxQuote
from loan.scoring import FACTOR_WEIGHTS, FACTOR_SUBFACTORS, derive_signal_values_from_user, profile_scoring_fields_complete, get_factor_breakdown, calculate_weighted_credit_score
from meter.models import Meter
from transactions.models import PaymentIntent, SandboxSettlement


def require_sandbox():
    if getattr(settings, "CONSUMER_SANDBOX_ENABLED", False) is not True:
        raise PermissionDenied({"code": "SANDBOX_DISABLED", "message": "The sandbox deployment profile is not enabled."})


def verified_consumer(owner):
    from accounts.models import Profile
    if (not owner.is_active or owner.is_suspended or owner.is_staff or owner.is_superuser
            or owner.user_role != User.CLIENT or owner.must_change_password
            or not Profile.objects.filter(user=owner, email_verified=True).exists()):
        raise PermissionDenied("An active verified consumer is required for the sandbox workflow.")


def policy():
    from backend.ugx_authorization import business_domain as ugx_authorization_enabled
    if ugx_authorization_enabled():
        from copy import deepcopy
        from transactions.ugx_authorization import AUTHORIZATION
        cfg = deepcopy(getattr(settings, "DEMO_POLICY", None) or demo_configuration({})[1])
        cfg.update(id='DEMO-UGX-MTN-MAP-v2', minimum='100', authorization=AUTHORIZATION, energy_environment='SANDBOX')
        return cfg
    if provider_mode() == LOCAL_DEMO:
        return getattr(settings, "DEMO_POLICY", None) or demo_configuration({})[1]
    return getattr(settings, "SANDBOX_POLICY", None) or sandbox_configuration({})[0]


def money(raw, currency=None):
    currency = currency or test_domain()[0]
    try:
        value = Decimal(str(raw))
        if (not value.is_finite() or value <= 0 or value > (1000000 if currency == "UGX" else 10000)
                or value != value.quantize(Decimal("1") if currency == "UGX" else Decimal("0.01"))):
            raise ValueError
        return value
    except (ValueError, ArithmeticError):
        raise ValidationError({"amount": "Use positive whole UGX DEMO, at most 1000000." if currency == "UGX" else "Use a positive EUR TEST amount in cents, at most 10000."}) from None


def request_uuid(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError({"client_request_id": "A UUID request ID is required."}) from None


def owned_test_meter(owner, meter_id, *, lock=False):
    from meter.sandbox_enrollment import sandbox_meter_authorized
    try:
        if isinstance(meter_id, bool) or str(meter_id) != str(int(meter_id)) or not 0 < int(meter_id) < 2**63:
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise PermissionDenied("Select an owned active prototype meter.") from None
    rows = Meter.objects.select_for_update() if lock else Meter.objects
    meter = rows.filter(pk=meter_id, user=owner, sandbox_inventory=True, status=Meter.STATUS_ACTIVE).first()
    if not meter or not sandbox_meter_authorized(meter, owner):
        raise PermissionDenied({"code": "AUTHORIZED_TEST_METER_REQUIRED", "message": "Add or select an active prototype meter linked to your account."})
    return meter


def assessment(owner, test_policy=None, *, meter_id=None):
    require_sandbox()
    verified_consumer(owner)
    from loan.prototype_lending import enabled as ugx_enabled, ugx_assessment
    if test_policy is None and ugx_enabled():
        return ugx_assessment(owner, meter_id)
    cfg = test_policy or policy()
    if cfg.get("environment") == "UGX_DEMO":
        from loan.demo_assessment import stored_demo_eligibility
        meter = owned_test_meter(owner, meter_id) if meter_id is not None else None
        return stored_demo_eligibility(owner, cfg, meter)
    if getattr(settings, "SANDBOX_EUR_LOANS_ENABLED", False) is not True:
        meter = owned_test_meter(owner, meter_id) if meter_id is not None else None
        return {"eligible": False, "reason": "EUR test loan assessment policy unavailable. UGX demo assessments cannot authorize EUR debt.",
                "score": None, "profile_score": None, "factors": None, "purchase_points": None,
                "maximum": None, "starter": False, "assessment_status": "UNAVAILABLE",
                "owner_id": owner.pk, "meter_id": meter.pk if meter else None,
                "policy_id": cfg["id"], "currency": "EUR", "environment": "MTN_SANDBOX"}
    currency = cfg.get("currency", "EUR")
    environment = cfg.get("environment", "MTN_SANDBOX")
    provider = "LOCAL_DEMO" if environment == "UGX_DEMO" else "MTN_SANDBOX"
    complete = profile_scoring_fields_complete(owner)
    factors = None
    profile_score = None
    if complete:
        categories = derive_signal_values_from_user(owner)
        factors = {}
        from types import SimpleNamespace
        signal = SimpleNamespace(**categories)
        factors = get_factor_breakdown(signal)["factor_scores"]
        profile_score = calculate_weighted_credit_score(signal)
    qualifying = SandboxSettlement.objects.filter(intent__owner=owner, intent__provider=provider,
        intent__currency=currency, currency=currency, environment=environment, intent__status="SETTLED", intent__purpose="PURCHASE",
        intent__energy_allocation__accounting_environment="UGX_DEMO" if environment == "UGX_DEMO" else "SANDBOX").exclude(intent__score_exclusion__isnull=False)
    total = qualifying.aggregate(total=Sum("billed"))["total"] or Decimal(0)
    points = min(cfg["purchase_score_cap"], int(total // Decimal(cfg["purchase_per_point"])))
    score = min(100, profile_score + points) if complete else None
    maximum = Decimal(cfg["starter_limit"]) if not complete else (
        Decimal(cfg["maximum"]) * Decimal("1.00" if score >= 90 else "0.75" if score >= 85 else "0.50" if score >= 80 else "0.25"))
    maximum = maximum.quantize(Decimal("1") if currency == "UGX" else Decimal("0.01"), rounding=ROUND_DOWN)
    reason = "Assessment pending; a stored score of at least 80% is required." if not complete else "Profile-based test assessment."
    eligible = complete and score >= max(80, cfg["score_threshold"])
    if not eligible:
        reason = f"A stored score of at least {max(80, cfg['score_threshold'])}% is required."
    active = SandboxLoan.objects.filter(owner=owner, status="DISBURSED", environment=environment, currency=currency).first()
    if active:
        eligible = False
        reason = "Existing overdue test debt must be repaid." if active.due_at < timezone.now() else "Repay the existing test loan before borrowing again."
    if LoanApplication.objects.filter(user=owner).exclude(status__in=["REJECTED", "COMPLETED"]).exists():
        eligible = False; reason = "Existing core-account obligations require separate review; prototype payments cannot repay them."
    return {"eligible": eligible, "reason": reason, "score": score, "profile_score": profile_score,
        "input_source": "SELF_REPORTED_PROFILE" if complete else "STARTER_NO_HISTORY",
        "categories": derive_signal_values_from_user(owner) if complete else None,
        "formula": {"major_weights": FACTOR_WEIGHTS,
                    "subfactors": {key: {"weights": {sub: str(weight) for sub, weight in row["weights"].items()},
                                           "scores": row["scores"]} for key, row in FACTOR_SUBFACTORS.items()},
                    "rounding": "Half-even integer factor scores, then half-even weighted mean; capped aggregate purchase bonus"},
        "factors": factors, "starter": False, "purchase_points": points, "qualifying_billed_test": str(total),
        **({"qualifying_billed_eur": str(total)} if currency == "EUR" else {}),
        "purchase_source_count": qualifying.count(), "maximum": str(maximum), "calculated_at": timezone.now().isoformat(),
        "policy_id": cfg["id"], "currency": currency, "environment": environment}


def energy_price(amount, cfg):
    units = (amount / Decimal(cfg["rate_per_kwh"])).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    billed = units * Decimal(cfg["rate_per_kwh"])
    return units, billed, amount - billed


def eur_pricing_available(cfg):
    """Never substitute a domestic UGX tariff or an implicit currency conversion."""
    try:
        rate = Decimal(cfg["rate_per_kwh"])
        return (cfg.get("currency") == "EUR" and str(cfg.get("id", "")).startswith("SANDBOX-")
                and rate.is_finite() and rate > 0)
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return False


def create_quote(owner, meter_id, raw_amount, purpose):
    require_sandbox()
    verified_consumer(owner)
    if purpose == 'PURCHASE' and test_domain()[2] == 'MTN_SANDBOX':
        from backend.demo_config import require_new_mtn_payments
        require_new_mtn_payments()
    meter = owned_test_meter(owner, meter_id)
    from loan.prototype_lending import lending_policy, lending_domain, enabled as ugx_enabled, require_lab_tokens
    currency, environment = lending_domain() if purpose == 'LOAN' else test_domain()[:2]
    from backend.ugx_authorization import business_domain as authorization_enabled
    if purpose == 'LOAN' and authorization_enabled() and not ugx_enabled():
        raise PermissionDenied({'code': 'UGX_LOANS_DISABLED', 'message': 'UGX loan applications are disabled by server configuration.'})
    amount = money(raw_amount, currency)
    cfg = lending_policy() if purpose == 'LOAN' else policy()
    if purpose == 'LOAN' and ugx_enabled():
        require_lab_tokens()
    if currency == "EUR" and not eur_pricing_available(cfg):
        raise ValidationError({"code": "EUR_TEST_PRICING_UNAVAILABLE", "message": "Configure a versioned EUR test price before requesting new energy. UGX tariffs cannot price EUR receipts."})
    if amount < Decimal(cfg["minimum"]) or amount > Decimal(cfg["maximum"]):
        raise ValidationError({"amount": f"Test quotes must be between {currency} {cfg['minimum']} and {cfg['maximum']}."})
    result = assessment(owner, None if ugx_enabled() else cfg, meter_id=meter.pk) if purpose == "LOAN" else None
    if purpose == "LOAN" and (not result["eligible"] or result["score"] is None or result["score"] < 80):
        raise ValidationError({"code": "LOAN_INELIGIBLE", "message": result["reason"]})
    if purpose == "LOAN" and amount > Decimal(result["maximum"]):
        raise ValidationError({"code": "LOAN_LIMIT_EXCEEDED", "message": "Requested principal exceeds this meter’s current loan limit."})
    pricing = None
    if currency == "UGX":
        from loan.demo_tariffs import quote_price
        units, billed, residual, pricing = quote_price(owner, amount)
    else:
        units, billed, residual = energy_price(amount, cfg)
    if units <= 0:
        raise ValidationError({"amount": "The test price produces less than 10 Wh."})
    interest = (amount * Decimal(cfg["interest_percent"]) / 100).quantize(Decimal("1") if currency == "UGX" else Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    terms = {"policy": cfg, "purpose": purpose, "owner_id": owner.pk, "meter_id": meter.pk,
        "amount": str(amount), "energy_kwh": str(units), "billed": str(billed), "residual": str(residual),
        "interest": str(interest if purpose == "LOAN" else Decimal("0.00")), "fee": cfg["fee"] if purpose == "LOAN" else "0.00",
        "total_due": str(amount + interest + Decimal(cfg["fee"])) if purpose == "LOAN" else "0.00",
        "assessment": result, **({"pricing": pricing} if pricing else {})}
    from backend.ugx_authorization import business_domain as authorization_enabled
    if purpose == 'PURCHASE' and authorization_enabled():
        terms['energy_environment'] = 'SANDBOX'
        require_lab_tokens(terms)
    if purpose == "LOAN":
        terms["due_at"] = (timezone.now() + timedelta(days=cfg["due_days"])).isoformat()
        if ugx_enabled():
            terms['energy_environment'] = 'SANDBOX'
            require_lab_tokens(terms)
    hashed = sha256(json.dumps(terms, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return SandboxQuote.objects.create(owner=owner, meter=meter, purpose=purpose, amount=amount, currency=currency, environment=environment, terms=terms,
        terms_hash=hashed, expires_at=timezone.now() + timedelta(minutes=cfg["quote_minutes"]))


def accepted_quote(owner, quote_id, terms_hash, purpose):
    try:
        quote = SandboxQuote.objects.select_for_update().get(pk=uuid.UUID(str(quote_id)), owner=owner, purpose=purpose)
    except (ValueError, SandboxQuote.DoesNotExist):
        raise NotFound("Quote not found.") from None
    from loan.prototype_lending import lending_domain, lending_policy
    expected_domain = lending_domain() if purpose == 'LOAN' else test_domain()[:2]
    if (quote.currency, quote.environment) != expected_domain:
        raise ValidationError({"code": "TEST_CURRENCY_MISMATCH", "message": "Obtain a quote for the current prototype currency and environment; old quotes are not converted."})
    if quote.terms_hash != terms_hash or sha256(json.dumps(quote.terms, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != quote.terms_hash:
        raise ValidationError({"code": "TERMS_MISMATCH", "message": "Review and accept the exact server quote."})
    if quote.expires_at <= timezone.now():
        raise ValidationError({"code": "QUOTE_EXPIRED", "message": "Get a new quote before submission."})
    owned_test_meter(owner, quote.meter_id, lock=True)
    if quote.environment == "UGX_DEMO":
        from loan.demo_tariffs import require_current_quote
        require_current_quote(owner, quote)
        if quote.terms["policy"] != (lending_policy() if purpose == 'LOAN' else policy()):
            raise ValidationError({"code": "QUOTE_STALE", "message": "Loan or purchase policy changed. Review a new quote."})
        if purpose == "LOAN":
            current = assessment(owner, meter_id=quote.meter_id)
            fields = ("assessment_id", "meter_id", "score", "maximum", "scoring_policy_version", "evidence_updated_at", "policy_id")
            if any(current.get(key) != quote.terms.get("assessment", {}).get(key) for key in fields):
                raise ValidationError({"code": "QUOTE_STALE", "message": "This meter’s assessment changed. Review a new quote."})
    return quote


def apply_loan(owner, quote_id, terms_hash, client_request_id):
    require_sandbox()
    request_id = request_uuid(client_request_id)
    with transaction.atomic():
        owner = User.objects.select_for_update().get(pk=owner.pk)
        verified_consumer(owner)
        prior = SandboxLoan.objects.filter(client_request_id=request_id).first()
        if prior:
            if prior.owner_id != owner.pk or str(prior.quote_id) != str(quote_id) or prior.quote.terms_hash != terms_hash:
                raise ValidationError({"code": "REQUEST_ID_CONFLICT"})
            from loan.prototype_lending import lending_domain
            if (prior.currency, prior.environment) != lending_domain():
                raise ValidationError({"code": "TEST_CURRENCY_MISMATCH"})
            return prior, False
        from backend.ugx_authorization import business_domain as authorization_enabled
        from loan.prototype_lending import enabled as ugx_enabled
        if authorization_enabled() and not ugx_enabled():
            raise PermissionDenied({'code': 'UGX_LOANS_DISABLED', 'message': 'UGX loan applications are disabled by server configuration.'})
        quote = accepted_quote(owner, quote_id, terms_hash, "LOAN")
        if quote.currency == "EUR" and getattr(settings, "SANDBOX_EUR_LOANS_ENABLED", False) is not True:
            raise ValidationError({"code": "EUR_LOAN_POLICY_UNAVAILABLE", "message": "New EUR loans need a reviewed automatic assessment policy. Existing debt and decisions are unchanged."})
        existing = SandboxLoan.objects.filter(quote=quote).first()
        if existing:
            raise ValidationError({"code": "QUOTE_ALREADY_USED", "message": "This quote already has an application."})
        # Pricing stays in accepted terms; eligibility uses current debt/limits.
        result = assessment(owner, meter_id=quote.meter_id) if quote.environment == "UGX_DEMO" else assessment(owner, quote.terms["policy"])
        if quote.environment == "UGX_DEMO" and result["assessment_status"] != "READY":
            raise ValidationError({"code": "ASSESSMENT_UNAVAILABLE", "message": result["reason"]})
        approved = result["eligible"] and quote.amount <= Decimal(result["maximum"])
        reason = "Approved under SANDBOX TEST POLICY; test entitlement allocated, meter application unconfirmed." if approved else (
            result["reason"] if not result["eligible"] else "Requested principal exceeds your current test limit.")
        loan = SandboxLoan.objects.create(owner=owner, meter=quote.meter, quote=quote, client_request_id=request_id,
            currency=quote.currency, environment=quote.environment,
            principal=quote.amount, total_due=Decimal(quote.terms["total_due"]) if approved else 0,
            terms=quote.terms, assessment=result, status="DISBURSED" if approved else "REJECTED", decision_reason=reason,
            due_at=datetime.fromisoformat(quote.terms["due_at"]) if approved else timezone.now() + timedelta(days=quote.terms["policy"]["due_days"]))
        if approved:
            from meter.allocation_service import authorize_sandbox_loan_allocation
            authorize_sandbox_loan_allocation(loan, Decimal(quote.terms["energy_kwh"]))
        AuditLog.objects.create(action_type=AuditLog.ACTION_LOAN_APPROVE if approved else AuditLog.ACTION_LOAN_REJECT,
            target_type=AuditLog.TARGET_LOAN, target_id=str(loan.pk),
            details={"environment": quote.environment, "automatic": True, "owner_id": owner.pk,
                     "quote_id": str(quote.pk), "policy": quote.terms["policy"], "assessment": result,
                     "decision": loan.status, "reason": reason})
        return loan, True


def loan_record(loan):
    allocation = getattr(loan, "energy_allocation", None)
    from loan.prototype_lending import REPAYMENT_MESSAGE
    from backend.demo_config import new_mtn_payments_paused
    matching = (loan.currency, loan.environment) == test_domain()[:2]
    from backend.ugx_authorization import missing_required_authorization
    repayment_available = matching and not missing_required_authorization() and not (test_domain()[2] == 'MTN_SANDBOX' and new_mtn_payments_paused())
    return {"id": str(loan.pk), "client_request_id": str(loan.client_request_id), "meter_id": loan.meter_id,
        "status": loan.status, "reason": loan.decision_reason, "currency": loan.currency, "environment": loan.environment,
        "principal": str(loan.principal), "total_due": str(loan.total_due), "outstanding": str(loan.outstanding),
        "applied_repayments": str(loan.applied_repayments),
        "due_at": loan.due_at.isoformat(), "closed_at": loan.closed_at.isoformat() if loan.closed_at else None,
        "created_at": loan.created_at.isoformat(), "terms": loan.terms, "assessment": loan.assessment,
        "allocation_id": allocation.pk if allocation else None,
        'energy_environment': allocation.accounting_environment if allocation else None,
        'repayment_available': repayment_available,
        'repayment_message': '' if repayment_available else 'UGX test repayment authorization is disabled by server configuration.' if missing_required_authorization() else REPAYMENT_MESSAGE if loan.currency == 'UGX' else 'Matching EUR payment servicing unavailable in this mode.',
        "allocated_kwh": str(allocation.amount_kwh) if allocation else None,
        "meter_application_confirmed": False}
