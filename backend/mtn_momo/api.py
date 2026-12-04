"""Owner-bound collection endpoints using the existing settlement authority."""
import uuid

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.throttling import SimpleRateThrottle

from loan.sandbox_api import SandboxConsumerView, SandboxPaymentView
from loan.sandbox_service import create_quote
from meter.models import Meter
from transactions.models import PaymentIntent
from transactions.payment_settlement import PaymentSettlementError
from transactions.reconciliation_policy import review_info
from transactions.sandbox_payments import reconcile_sandbox_payment, receipt


class MoMoPaymentView(SandboxPaymentView):
    def post(self, request):
        if not isinstance(request.data, dict):
            raise ValidationError({'message': 'Send a JSON object with amount and payer_msisdn.'})
        data = dict(request.data)
        data.setdefault('client_request_id', request.headers.get('Idempotency-Key'))
        try:
            uuid.UUID(str(data.get('client_request_id')))
        except (ValueError, TypeError, AttributeError):
            raise ValidationError({'message': 'Supply a UUID Idempotency-Key for retry-safe payment initiation.'}) from None
        if 'purpose' not in data:
            # The compact amount/phone API selects the sole owned test meter.
            # Multi-meter clients keep the accepted quote and explicit meter context.
            prior = PaymentIntent.objects.filter(owner=request.user, client_request_id=data['client_request_id']).first()
            if prior:
                data.update(purpose=prior.purpose, quote_id=str(prior.sandbox_quote_id),
                            terms_hash=prior.sandbox_quote.terms_hash, accept_test_terms=True)
            else:
                meters = list(Meter.objects.filter(user=request.user, sandbox_inventory=True, status='ACTIVE')[:2])
                if len(meters) != 1:
                    raise ValidationError({'message': 'Select an owned meter and review its purchase quote first.'})
                quote = create_quote(request.user, meters[0].pk, data.get('amount'), 'PURCHASE')
                data.update(purpose='PURCHASE', quote_id=str(quote.pk), terms_hash=quote.terms_hash, accept_test_terms=True)
        from transactions.sandbox_payments import create_payment
        try:
            intent, created = create_payment(request.user, data)
            if created:
                intent, _ = reconcile_sandbox_payment(intent.pk, source='web')
        except PaymentSettlementError as exc:
            return Response({'code': 'MTN_UNAVAILABLE', 'message': str(exc)}, status=503)
        return Response({'payment': receipt(intent), 'reused': not created}, status=202 if created else 200)


def refresh_status(row, *, source='web'):
    # A GET/callback never initiates or resubmits a collection. Respect backoff.
    from transactions.checkouts import classification
    if classification(row) == 'NEVER_SUBMITTED':
        return row
    if row.status == 'PENDING' and row.reconcile_after <= timezone.now() and review_info(row)['automatic']:
        row, _ = reconcile_sandbox_payment(row.pk, status_only=True, source=source)
    return row


class MoMoStatusView(SandboxConsumerView):
    def get(self, request, reference_id):
        row = get_object_or_404(PaymentIntent, owner=request.user, provider='MTN_SANDBOX', provider_reference=reference_id)
        try:
            row = refresh_status(row)
        except PaymentSettlementError:
            pass  # Unavailable evidence cannot turn a payment into a failure.
        response = Response({'payment': receipt(row)})
        response['Cache-Control'] = 'private, no-store'
        return response


class CallbackThrottle(SimpleRateThrottle):
    scope = 'momo_callback'
    rate = '30/min'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope':self.scope, 'ident':self.get_ident(request)}


@method_decorator(transaction.non_atomic_requests, name='dispatch')
class MoMoCallbackView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [CallbackThrottle]

    def post(self, request):
        # MTN callbacks are hints, never settlement evidence. Verify using MTN GET.
        if not isinstance(request.data, dict):
            return Response(status=202)
        external = request.data.get('externalId')
        reference = request.headers.get('X-Reference-Id') or request.data.get('referenceId')
        rows = PaymentIntent.objects.filter(provider='MTN_SANDBOX')
        if reference:
            try:
                rows = rows.filter(provider_reference=uuid.UUID(str(reference)))
            except (ValueError, TypeError, AttributeError):
                return Response(status=202)
        elif not isinstance(external, str) or not external:
            return Response(status=202)
        if external:
            rows = rows.filter(provider_external_id=external)
        row = rows.first()
        if row:
            try:
                refresh_status(row, source='web')
            except PaymentSettlementError:
                pass
        # Do not expose receipt, owner, or lookup existence to anonymous callers.
        return Response(status=202)
