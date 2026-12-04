"""Targeted preview/status-only repair. Never creates or resubmits a charge."""
import json
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from loan.sandbox_service import require_sandbox
from mtn_momo.provenance import credential_identity, submission_assessment
from transactions.checkouts import checkout_info, expire_checkout
from transactions.models import PaymentIntent, SandboxCheckout


class Command(BaseCommand):
    help = 'Preview selected MTN references and related attempts; --lookup reads MTN, --apply expires locally and reconciles status only.'

    def add_arguments(self, parser):
        parser.add_argument('--reference', action='append', required=True, type=uuid.UUID)
        parser.add_argument('--lookup', action='store_true')
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        require_sandbox()
        if options['lookup'] and options['apply']:
            raise CommandError('Choose read-only --lookup or explicit --apply.')
        if len(options['reference']) > 20:
            raise CommandError('Select at most 20 references.')
        rows = list(PaymentIntent.objects.filter(provider='MTN_SANDBOX', currency__in=['EUR', 'UGX'],
                    provider_reference__in=options['reference']).order_by('initiated_at', 'pk'))
        if len(rows) != len(set(options['reference'])):
            raise CommandError('One or more selected MTN references were not found; nothing changed.')
        roots = set()
        for row in rows:
            checkout = getattr(row, 'checkout', None)
            if checkout:
                roots.add(checkout.root_id or checkout.pk)
        related = SandboxCheckout.objects.filter(root_id__in=roots).values_list('intent_id', flat=True)
        root_intents = SandboxCheckout.objects.filter(pk__in=roots).values_list('intent_id', flat=True)
        ids = {row.pk for row in rows} | set(related) | set(root_intents)
        rows = PaymentIntent.objects.filter(pk__in=ids).order_by('initiated_at', 'pk')
        self.stdout.write(json.dumps({'mode': 'APPLY_STATUS_ONLY' if options['apply'] else 'READ_ONLY_LOOKUP' if options['lookup'] else 'PREVIEW',
            'current_process_credentials': credential_identity(settings.MTN_SANDBOX_CONFIG),
            'submissions_allowed': False, 'selected_and_related': rows.count()}))
        for row in rows:
            result = {}
            if options['apply']:
                from transactions.sandbox_payments import reconcile_sandbox_payment
                expire_checkout(row.pk)
                row, effect = reconcile_sandbox_payment(row.pk, status_only=True, source='operator')
                result['business_effect_applied_now'] = effect
            elif options['lookup']:
                from io import StringIO
                from django.core.management import call_command
                output = StringIO()
                call_command('inspect_mtn_sandbox_payment', reference=str(row.provider_reference), lookup=True, stdout=output)
                result['lookup'] = json.loads(output.getvalue())
            context = row.sandbox_context or {}
            pricing = context.get('terms', {}).get('pricing', {}).get('inputs', {})
            info = checkout_info(row)
            result.update(reference=str(row.provider_reference), status=row.status, submission_state=row.submission_state,
                checkout=info, initiated_at=row.initiated_at.isoformat(), billing_month=pricing.get('month'),
                is_frozen_retry=bool(info['replaces_reference']),
                submission_credentials=context.get('mtn_submission_credentials', 'LEGACY_PROVENANCE_UNKNOWN'),
                observed_processes=context.get('mtn_diagnostics', {}))
            from transactions.reconciliation_policy import review_info
            result.update(original_submission=submission_assessment(row), reconciliation=review_info(row))
            self.stdout.write(json.dumps(result, sort_keys=True))
