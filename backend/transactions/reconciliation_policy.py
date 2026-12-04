"""Bound automatic lookups without inventing an external payment outcome."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from transactions.models import PaymentIntent

AUTOMATIC_UNKNOWN_LIMIT = 12
REVIEW_REQUIRED = 'REVIEW_REQUIRED'


def unknown_reference_candidates(now=None):
    now = now or timezone.now()
    return PaymentIntent.objects.filter(
        provider='MTN_SANDBOX', currency__in=['EUR', 'UGX'], status='PENDING',
        initiated_at__lte=now-timedelta(seconds=300),
        reconcile_attempts__gte=AUTOMATIC_UNKNOWN_LIMIT,
        sandbox_context__mtn_diagnostics__status_lookup__http_status=404,
        sandbox_context__mtn_diagnostics__status_lookup__provider_status='UNKNOWN',
    )


def manual_review_rows():
    return PaymentIntent.objects.filter(
        sandbox_context__mtn_reconciliation_review__state=REVIEW_REQUIRED)


def review_reason(intent, now=None):
    if intent.provider != 'MTN_SANDBOX' or intent.status != 'PENDING':
        return None
    context = intent.sandbox_context or {}
    saved = context.get('mtn_reconciliation_review', {})
    if saved.get('state') == REVIEW_REQUIRED:
        return saved.get('reason') or 'UNKNOWN_REFERENCE_LOOKUP_LIMIT'
    observation = context.get('mtn_diagnostics', {}).get('status_lookup', {})
    if (intent.initiated_at+timedelta(seconds=300) <= (now or timezone.now())
            and intent.reconcile_attempts >= AUTOMATIC_UNKNOWN_LIMIT
            and observation.get('http_status') == 404
            and observation.get('provider_status') == 'UNKNOWN'):
        return 'UNKNOWN_REFERENCE_LOOKUP_LIMIT'
    return None


def hold_for_review_locked(intent, now=None):
    """Caller holds the intent lock; no provider call, cancellation or settlement."""
    now = now or timezone.now()
    reason = review_reason(intent, now)
    if reason is None:
        return False
    context = dict(intent.sandbox_context or {})
    if context.get('mtn_reconciliation_review', {}).get('state') != REVIEW_REQUIRED:
        context['mtn_reconciliation_review'] = {
            'state': REVIEW_REQUIRED, 'reason': reason, 'held_at': now.isoformat(),
            'attempts_at_hold': intent.reconcile_attempts,
            'automatic_attempt_limit': AUTOMATIC_UNKNOWN_LIMIT,
            'recovery': 'Explicit status-only operator review; never resubmit this reference.',
        }
        intent.sandbox_context = context
        intent.reconcile_after = max(intent.reconcile_after, now+timedelta(days=1))
        intent.save(update_fields=['sandbox_context', 'reconcile_after'])
    return True


def hold_historical_unknowns(limit=100, stop_before=None):
    import time
    now = timezone.now()
    rows = unknown_reference_candidates(now).exclude(pk__in=manual_review_rows().values('pk'))
    ids = list(rows.order_by('pk').values_list('pk', flat=True)[:limit])
    held = []
    for pk in ids:
        if stop_before is not None and time.monotonic() >= stop_before:
            break
        with transaction.atomic():
            row = PaymentIntent.objects.select_for_update().get(pk=pk)
            if row.reconcile_lease_until and row.reconcile_lease_until > timezone.now():
                continue
            if hold_for_review_locked(row):
                held.append(pk)
    return held


def review_info(intent):
    reason = review_reason(intent)
    state = 'RESOLVED' if intent.status != 'PENDING' else REVIEW_REQUIRED if reason else 'AUTOMATIC'
    return {'state': state, 'automatic': state == 'AUTOMATIC', 'reason': reason,
            'automatic_unknown_limit': AUTOMATIC_UNKNOWN_LIMIT,
            'provider_outcome': 'UNCONFIRMED' if intent.status == 'PENDING' else intent.status}
