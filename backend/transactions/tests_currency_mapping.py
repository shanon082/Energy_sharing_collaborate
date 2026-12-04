"""Real adapter paths with synthetic HTTP transport and isolated PostgreSQL."""
import copy
from decimal import Decimal
from unittest.mock import Mock, patch
import uuid

from django.test import SimpleTestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from loan.sandbox_service import create_quote
from meter.models import EnergyAllocation, EnergyKeypadToken
from meter.tests_mtn_device import MTNFixture
from mtn_momo.currency_mapping import provider_money, provider_msisdn, normalize_msisdn, LEGACY_POLICY
from transactions.checkouts import ensure_checkout, retry_checkout
from transactions.models import PaymentIntent, SandboxUGXSettlement
from transactions.sandbox_payments import create_payment, receipt
from transactions.tests_ugx_authorization import MAPPING
from transactions.ugx_authorization import LEGACY_AUTHORIZATION, create_instruction, digest


def legacy_purchase(owner, meter, payer='46733123454'):
    """Frozen v1 fixture, shaped exactly like pre-migration hosted records."""
    quote = create_quote(owner, meter.pk, '10000', 'PURCHASE')
    terms = copy.deepcopy(quote.terms)
    terms['policy']['authorization'] = LEGACY_AUTHORIZATION
    terms['policy']['id'] = 'DEMO-UGX-MTN-AUTH-v1'
    quote.terms = terms
    quote.terms_hash = digest(terms)
    quote.save(update_fields=['terms', 'terms_hash'])
    reference, instruction = uuid.uuid4(), uuid.uuid4()
    intent = PaymentIntent.objects.create(owner=owner, purpose='PURCHASE', meter=meter,
        sandbox_quote=quote, amount=1, currency='EUR', provider='MTN_SANDBOX',
        provider_reference=reference, provider_external_id='legacy-'+str(reference), client_request_id=uuid.uuid4(),
        submission_state='ACCEPTED', sandbox_context={'version':3, 'authorization_policy':LEGACY_POLICY,
            'instruction_id':str(instruction), 'currency':'EUR', 'environment':'MTN_SANDBOX',
            'purpose':'PURCHASE', 'owner_id':owner.pk, 'meter_id':meter.pk, 'terms':terms, 'msisdn':payer})
    create_instruction(intent, quote, quote.amount, instruction)
    ensure_checkout(intent)
    return intent


class CurrencyMappingUnitTests(SimpleTestCase):
    def test_http_service_sends_full_amount_and_environment_specific_currency(self):
        from mtn_momo.services import MTNMoMoService
        for environment, currency, payer, base in (
            ('sandbox', 'EUR', '46733123499', 'https://sandbox.momodeveloper.mtn.com'),
            ('mtnuganda', 'UGX', '256771234560', 'https://proxy.momoapi.mtn.com'),
        ):
            cfg = {'ENVIRONMENT':environment,'BASE_URL':base,'SUBSCRIPTION_KEY':'synthetic-only',
                   'API_USER_ID':'synthetic-only','API_KEY':'synthetic-only'}
            with override_settings(MTN_MOMO_CONFIG=cfg):
                adapter = MTNMoMoService()
                with patch.object(adapter, 'get_api_token', return_value='synthetic-only'), \
                        patch('mtn_momo.services.requests.post', return_value=Mock(status_code=202)) as post:
                    result = adapter.request_payment(1000, '0771234560', str(uuid.uuid4()), 'synthetic-payment')
            self.assertEqual(result['status'], 'PENDING')
            self.assertEqual(post.call_args.args[0], base+'/collection/v1_0/requesttopay')
            self.assertEqual(post.call_args.kwargs['headers']['X-Target-Environment'], environment)
            self.assertEqual(post.call_args.kwargs['json']['amount'], '1000')
            self.assertEqual(post.call_args.kwargs['json']['currency'], currency)
            self.assertEqual(post.call_args.kwargs['json']['payer']['partyId'], payer)

    def test_exact_numeric_amount_and_production_currency(self):
        for amount in (100, 1000, 1751, 1000000):
            self.assertEqual(provider_money(amount, 'sandbox'), (str(amount), 'EUR'))
            self.assertEqual(provider_money(amount, 'mtnuganda'), (str(amount), 'UGX'))
        for amount in (0, -1, 'NaN', 'Infinity', '100.5', True, 1000001):
            with self.assertRaises(ValueError): provider_money(amount, 'sandbox')
        with self.assertRaises(ValueError): provider_money(1000, 'production')

    def test_phone_aliases_are_transport_mapping_not_local_outcomes(self):
        self.assertEqual(normalize_msisdn('0771234560'), '256771234560')
        self.assertEqual(provider_msisdn('0771234560', 'sandbox'), '46733123499')
        self.assertEqual(provider_msisdn('256771234561', 'sandbox'), '46733123450')
        self.assertEqual(provider_msisdn('256771234562', 'sandbox'), '46733123453')
        self.assertEqual(provider_msisdn('0771234561', 'mtnuganda'), '256771234561')
        for invalid in ('077123456', '256671234560', 'invalid', '+256771234560'):
            with self.assertRaises(ValueError): normalize_msisdn(invalid)


@override_settings(**MAPPING)
class CurrencyMappingAPITests(MTNFixture, TransactionTestCase):
    def response(self, body=None, status=200):
        result = Mock(status_code=status)
        result.json.return_value = body
        return result

    def initiate(self, phone='0771234560', amount=1000, key=None):
        key = key or uuid.uuid4()
        with patch('mtn_momo.sandbox.requests.post', side_effect=[
                self.response({'access_token':'synthetic-only'}), self.response(status=202)]) as post:
            result = self.client.post('/api/momo/payments/', {'amount':amount,'payer_msisdn':phone},
                format='json', HTTP_IDEMPOTENCY_KEY=str(key), **self.headers)
        self.assertEqual(result.status_code, 202, result.data)
        intent = PaymentIntent.objects.get(client_request_id=key)
        sent = post.call_args.kwargs
        self.assertEqual(sent['headers']['X-Reference-Id'], str(intent.provider_reference))
        self.assertEqual(sent['json']['amount'], str(amount))
        self.assertEqual(sent['json']['currency'], 'EUR')
        self.assertEqual(sent['json']['payer']['partyId'], provider_msisdn(phone, 'sandbox'))
        self.assertEqual((intent.currency, intent.amount), ('UGX', Decimal(amount)))
        self.assertEqual(intent.payer_msisdn, normalize_msisdn(phone))
        self.assertEqual(intent.status, 'PENDING')
        self.assertIn('mtn_submission_credentials', intent.sandbox_context)
        self.assertEqual(receipt(intent)['provider_receipt']['amount'], str(amount))
        return intent

    def lookup(self, intent, status='SUCCESSFUL', **changes):
        self.due(intent)
        body = {'status':status, 'currency':'EUR', 'amount':str(intent.amount),
            'externalId':intent.provider_external_id, 'financialTransactionId':'verified-'+str(intent.provider_reference),
            'payer':{'partyId':intent.sandbox_context['provider_payer_msisdn']}, **changes}
        return patch('mtn_momo.sandbox.requests.post', return_value=self.response({'access_token':'synthetic-only'})), \
            patch('mtn_momo.sandbox.requests.get', return_value=self.response(body))

    def test_compact_post_get_settlement_duplicate_and_owner_scope(self):
        intent = self.initiate()
        self.assertFalse(EnergyAllocation.objects.exists())
        with patch('mtn_momo.sandbox.requests.post') as post:
            retry = self.client.post('/api/momo/payments/', {'amount':1000,'payer_msisdn':'256771234560'},
                format='json', HTTP_IDEMPOTENCY_KEY=str(intent.client_request_id), **self.headers)
        self.assertEqual(retry.status_code, 200)
        post.assert_not_called()
        auth, get = self.lookup(intent)
        with auth, get as lookup:
            result = self.client.get(f'/api/momo/status/{intent.provider_reference}/', **self.headers)
        self.assertEqual(result.data['payment']['status'], 'SETTLED')
        self.assertTrue(lookup.call_args.args[0].endswith(str(intent.provider_reference)))
        self.assertEqual(EnergyAllocation.objects.count(), 1)
        self.assertEqual(EnergyKeypadToken.objects.count(), 1)
        self.assertEqual(SandboxUGXSettlement.objects.count(), 1)
        self.client.get(f'/api/momo/status/{intent.provider_reference}/', **self.headers)
        self.assertEqual(EnergyKeypadToken.objects.count(), 1)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f'/api/momo/status/{intent.provider_reference}/', **self.headers).status_code, 404)

    def test_failure_standin_stays_pending_until_provider_and_grants_nothing(self):
        intent = self.initiate('256771234561')
        self.assertEqual(intent.status, 'PENDING')
        auth, get = self.lookup(intent, 'FAILED')
        with auth, get:
            result = self.client.get(f'/api/v1/momo/status/{intent.provider_reference}/', **self.headers)
        self.assertEqual(result.data['payment']['status'], 'FAILED')
        self.assertFalse(EnergyAllocation.objects.exists())

    def test_unsigned_callback_success_cannot_override_verified_pending_or_amount(self):
        intent = self.initiate()
        anonymous = APIClient()
        auth, get = self.lookup(intent, 'PENDING')
        with auth, get:
            response = anonymous.post('/api/momo/callback/', {'externalId':intent.provider_external_id,'status':'SUCCESSFUL'}, format='json', **self.headers)
        self.assertEqual(response.status_code, 202)
        intent.refresh_from_db(); self.assertEqual(intent.status, 'PENDING')
        self.assertFalse(EnergyKeypadToken.objects.exists())
        auth, get = self.lookup(intent, 'SUCCESSFUL', amount='1.00')
        with auth, get:
            anonymous.post('/api/momo/callback/', {'externalId':intent.provider_external_id,'status':'SUCCESSFUL'}, format='json', **self.headers)
        intent.refresh_from_db(); self.assertEqual(intent.reconciliation_error, 'EVIDENCE_AMOUNT')
        self.assertFalse(EnergyAllocation.objects.exists())
        auth, get = self.lookup(intent)
        with auth, get:
            anonymous.post('/api/momo/callback/', {'externalId':intent.provider_external_id,'status':'FAILED'}, format='json', **self.headers)
        intent.refresh_from_db(); self.assertEqual(intent.status, 'SETTLED')
        self.assertEqual(EnergyKeypadToken.objects.count(), 1)

    def test_legacy_eur1_and_full_amount_retry_fulfill_same_operation_once(self):
        from datetime import timedelta
        from django.utils import timezone
        old = legacy_purchase(self.owner, self.meter)
        PaymentIntent.objects.filter(pk=old.pk).update(initiated_at=timezone.now()-timedelta(seconds=301))
        replacement, _ = retry_checkout(self.owner, old.provider_reference, {'client_request_id':str(uuid.uuid4()),
            'accept_test_terms':True,'payer_msisdn':'256771234560'})
        self.assertEqual((replacement.currency, replacement.amount), ('UGX', 10000))
        self.assertEqual(replacement.checkout.root_id, old.checkout.pk)
        PaymentIntent.objects.filter(pk=replacement.pk).update(submission_state='ACCEPTED')
        self.provider(old, 'SUCCESSFUL')
        auth, get = self.lookup(replacement)
        with auth, get:
            result = self.client.get(f'/api/momo/status/{replacement.provider_reference}/', **self.headers)
        self.assertEqual(result.data['payment']['status'], 'SETTLED')
        self.assertEqual(EnergyKeypadToken.objects.count(), 1)
        self.assertEqual(SandboxUGXSettlement.objects.count(), 1)
        old.refresh_from_db(); self.assertEqual((old.currency, old.amount), ('EUR', 1))

    def test_minimum_integer_and_idempotency_are_checked_before_provider_io(self):
        with patch('mtn_momo.sandbox.requests.post') as post:
            for amount in (99, '100.5', 'NaN'):
                response = self.client.post('/api/momo/payments/', {'amount':amount,'payer_msisdn':'0771234560'},
                    format='json', HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()), **self.headers)
                self.assertEqual(response.status_code,400)
            response = self.client.post('/api/momo/payments/', {'amount':1000,'payer_msisdn':'0771234560'},
                format='json', **self.headers)
            self.assertEqual(response.status_code,400)
        post.assert_not_called()
        self.assertFalse(PaymentIntent.objects.exists())

    def test_timeout_is_local_checkout_state_not_fabricated_provider_failure(self):
        from datetime import timedelta
        from django.utils import timezone
        intent = self.initiate('256771234562')
        PaymentIntent.objects.filter(pk=intent.pk).update(initiated_at=timezone.now()-timedelta(seconds=301))
        auth, get = self.lookup(intent, 'PENDING')
        with auth, get:
            response = self.client.get(f'/api/momo/status/{intent.provider_reference}/', **self.headers)
        row = response.data['payment']
        self.assertEqual(row['status'],'PENDING')
        self.assertEqual(row['checkout']['message'],'Cancelled — confirmation timeout')
        self.assertTrue(row['checkout']['expired'])
        self.assertFalse(EnergyAllocation.objects.exists())
