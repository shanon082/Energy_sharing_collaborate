"""Finite scheduled provider reconciliation, never a Celery/eager shortcut."""
import time
import signal
import uuid
from datetime import timedelta
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.db.models import Q, Case, When, Value, IntegerField
from transactions.models import PaymentIntent
from transactions.sandbox_payments import reconcile_sandbox_payment
from loan.sandbox_service import require_sandbox
from backend.demo_config import require_mtn_sandbox, provider_mode, new_mtn_payments_paused
from mtn_momo.sandbox import MTNSandbox
from rest_framework.exceptions import PermissionDenied


class Command(BaseCommand):
    help = "Dry-run due MTN sandbox intents; --run performs bounded trusted reconciliation."

    def add_arguments(self, parser):
        parser.add_argument("--run", action="store_true")
        parser.add_argument("--limit", type=int, default=2)
        parser.add_argument("--max-seconds", type=int, default=50)
        parser.add_argument('--reference', type=uuid.UUID)
        parser.add_argument('--status-only', action='store_true')
        parser.add_argument('--follow-seconds', type=int, default=0,
                            help='Bounded CLI-only follow-up of active checkouts (0–20 seconds).')

    def handle(self, *args, **options):
        require_sandbox()
        require_mtn_sandbox(recovery=True)
        if not 1 <= options["limit"] <= 10 or not 25 <= options["max_seconds"] <= 120:
            raise CommandError("Use limit 1–10 and max-seconds 25–120.")
        if not 0 <= options['follow_seconds'] <= 20 or options['follow_seconds'] + 25 > options['max_seconds']:
            raise CommandError('Use follow-seconds 0–20 with at least 25 seconds of request headroom.')
        targeted = options['reference'] is not None
        if targeted != options['status_only']:
            raise CommandError('Use --reference and --status-only together. A targeted recovery can never submit a charge.')
        from transactions.checkouts import overdue_checkouts, expire_due_checkouts, SUBMISSION_PROOF
        from transactions.reconciliation_policy import (
            manual_review_rows, unknown_reference_candidates, hold_historical_unknowns)
        def due_ids():
            now = timezone.now()
            rows = PaymentIntent.objects.filter(provider="MTN_SANDBOX", currency__in=["EUR", "UGX"], status="PENDING").filter(
                Q(reconcile_lease_until__isnull=True) | Q(reconcile_lease_until__lte=now)).exclude(checkout__initiation_cancelled_at__isnull=False)
            rows = rows.filter(provider_reference=options['reference']) if targeted else rows.filter(reconcile_after__lte=now)
            if not targeted:
                rows = rows.exclude(pk__in=manual_review_rows().values('pk')).exclude(
                    pk__in=unknown_reference_candidates(now).values('pk'))
            if not targeted and (provider_mode() != "MTN_SANDBOX" or new_mtn_payments_paused()):
                # Only provably unsubmitted NEW records are paused. Ambiguous
                # metadata still needs status recovery under its original provider.
                rows = rows.exclude(submission_state="NEW", reconcile_attempts=0,
                    reconcile_lease_id__isnull=True, reconcile_lease_until__isnull=True,
                    sandbox_context__has_key='checkout_submission_proof',
                    sandbox_context__checkout_submission_proof=SUBMISSION_PROOF)
            # Old unknown outcomes must not starve a newly accepted checkout.
            rows = rows.annotate(checkout_priority=Case(
                When(initiated_at__gt=now-timedelta(seconds=300), then=Value(0)),
                default=Value(1), output_field=IntegerField()))
            active = list(rows.filter(checkout_priority=0).order_by('reconcile_after', '-initiated_at')
                          .values_list('pk', flat=True)[:options['limit']])
            old = list(rows.filter(checkout_priority=1).order_by('reconcile_after', 'pk')
                       .values_list('pk', flat=True)[:options['limit']])
            if active and old and options['limit'] > 1:
                return (active[:options['limit']-1] + old[:1])
            return (active + old)[:options['limit']]
        if not options["run"]:
            self.stdout.write(f'DRY_RUN historical_review_ids={list(unknown_reference_candidates().values_list("pk", flat=True)[:100])}; no writes')
            self.stdout.write(f'DRY_RUN overdue_checkout_ids={list(overdue_checkouts().values_list("pk", flat=True)[:20])}; no writes')
            self.stdout.write(f"DRY_RUN due_intent_ids={due_ids()}; no provider call")
            return
        started = time.monotonic()
        def deadline(signum, frame):
            raise CommandError("Sandbox reconciliation deadline reached; pending outcomes retained for subsequent review.")
        previous = signal.getsignal(signal.SIGALRM)
        signal.signal(signal.SIGALRM, deadline)
        signal.alarm(options["max_seconds"])
        try:
            held = [] if targeted else hold_historical_unknowns(stop_before=started+options['max_seconds']-25)
            self.stdout.write(f'manual_review_intent_ids={held}; external outcomes unchanged')
            expired = [] if targeted else expire_due_checkouts(limit=20, stop_before=started+options['max_seconds']-25)
            self.stdout.write(f'local_checkout_expiry_ids={expired}; provider outcomes unchanged')
            ids = due_ids()
            if ids:
                MTNSandbox(recovery=True)  # existing references retain their original provider
            for pk in ids:
                if time.monotonic() - started > options["max_seconds"] - 25:
                    break
                try:
                    row, applied = reconcile_sandbox_payment(pk, status_only=targeted, source='operator' if targeted else 'scheduled')
                except PermissionDenied:
                    self.stdout.write(f"intent_id={pk} BLOCKED_NEW_COLLECTION; retained")
                    continue
                self.stdout.write(f"intent_id={pk} status={row.status} submission={row.submission_state} effect={applied} error={row.reconciliation_error or 'none'}")
            # Only the finite CLI job follows up. HTTP handlers do one bounded call.
            follow_until = min(time.monotonic()+options['follow_seconds'], started+options['max_seconds']-25)
            while not targeted and options['follow_seconds'] and time.monotonic() < follow_until:
                active_rows = PaymentIntent.objects.filter(pk__in=ids, status='PENDING',
                    initiated_at__gt=timezone.now()-timedelta(seconds=300),
                    checkout__initiation_cancelled_at__isnull=True)
                if not active_rows.exists():
                    break
                due = list(active_rows.filter(reconcile_after__lte=timezone.now()).values_list('pk', flat=True))
                if not due:
                    time.sleep(min(1, max(0, follow_until-time.monotonic())))
                    continue
                for pk in due:
                    if time.monotonic() >= follow_until:
                        break
                    row, applied = reconcile_sandbox_payment(pk, source='scheduled')
                    self.stdout.write(f'intent_id={pk} status={row.status} effect={applied} error={row.reconciliation_error or "none"}')
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
