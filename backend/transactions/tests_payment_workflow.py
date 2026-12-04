"""Exact provider/reference, recovery, rotation and new-operation contracts."""
from datetime import timedelta
from decimal import Decimal
from io import StringIO
import json
import uuid
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from loan.sandbox_service import create_quote, apply_loan
from loan.tests_sandbox import CONFIG
from meter.models import EnergyAllocation, EnergyKeypadToken
from meter.tests_mtn_device import MTNFixture
from mtn_momo.provenance import credential_identity, submission_assessment
from transactions.checkouts import retry_checkout
from transactions.models import PaymentIntent, SandboxSettlement, SandboxUGXSettlement
from transactions.sandbox_payments import create_payment, reconcile_sandbox_payment
from transactions.tests_ugx_authorization import MAPPING


@override_settings(**MAPPING)
class PaymentWorkflowTests(MTNFixture, TransactionTestCase):
    def purchase(self, amount='10000', meter=None):
        return super().purchase(amount, meter)

    def age(self, row):
        PaymentIntent.objects.filter(pk=row.pk).update(initiated_at=timezone.now()-timedelta(seconds=301),
            submission_state='ACCEPTED', reconcile_after=timezone.now()-timedelta(seconds=1))
        return PaymentIntent.objects.get(pk=row.pk)

    def http(self, body=None, status=200):
        response = Mock(status_code=status)
        response.json.return_value = body
        return response

    def body(self, row, **changes):
        return {'status':'SUCCESSFUL', 'externalId':row.provider_external_id, 'amount':str(row.amount),
            'currency':'EUR', 'financialTransactionId':'synthetic-'+str(row.provider_reference),
            'payer':{'partyIdType':'MSISDN', 'partyId':row.sandbox_context['msisdn']}, **changes}

    def submit(self, row, source='web'):
        with patch('mtn_momo.sandbox.requests.post', side_effect=[
            self.http({'access_token':'synthetic-private-token'}),self.http(status=202)]):
            row, effect = reconcile_sandbox_payment(row.pk, source=source)
        self.assertFalse(effect)
        self.assertEqual(row.status, 'PENDING')
        self.assertEqual(row.submission_state, 'ACCEPTED')
        return row

    def test_web_and_job_observations_record_actual_credentials_without_secrets(self):
        row = self.submit(self.purchase())
        context = row.sandbox_context
        self.assertEqual(context['mtn_submission_credentials'], credential_identity(CONFIG))
        self.assertEqual(context['mtn_diagnostics']['submission']['source'], 'web')
        self.assertEqual(context['mtn_diagnostics']['submission']['request_reference'],str(row.provider_reference))
        self.assertEqual(submission_assessment(row)['finding'],'ACCEPTED')
        self.assertTrue(submission_assessment(row)['reference_match'])
        self.assertEqual(context['mtn_diagnostics']['authentication']['code'], 'NONE')
        self.due(row)
        self.provider(row, 'SUCCESSFUL')
        row.refresh_from_db()
        observed = json.dumps(row.sandbox_context['mtn_diagnostics'])
        self.assertNotIn('synthetic-private-token', observed)
        self.assertNotIn(CONFIG['API_KEY'], observed)
        self.assertNotIn(row.sandbox_context['msisdn'], observed)
        self.assertEqual(row.status, 'SETTLED')

    def test_explicit_new_operation_uses_fresh_quote_and_does_not_join_expired_root(self):
        old = self.age(self.purchase())
        quote = create_quote(self.owner, self.meter.pk, '12000', 'PURCHASE')
        payload = {'purpose':'PURCHASE','quote_id':str(quote.pk),'terms_hash':quote.terms_hash,
            'client_request_id':str(uuid.uuid4()),'msisdn':'56733123453','accept_test_terms':True}
        with self.assertRaises(ValidationError):
            create_payment(self.owner, payload)
        new, created = create_payment(self.owner, {**payload,'new_operation':True})
        self.assertTrue(created)
        self.assertIsNone(new.checkout.root_id)
        self.assertIsNone(new.checkout.replaces_id)
        self.assertEqual(new.ugx_instruction.amount, Decimal('12000'))
        self.assertEqual(new.sandbox_quote.terms, quote.terms)
        self.assertEqual(new.sandbox_quote.terms['pricing']['inputs']['month'],timezone.localdate().strftime('%Y-%m'))
        self.assertNotEqual(new.client_request_id,old.client_request_id)

    def test_open_checkout_still_rejects_a_new_charge(self):
        self.purchase()
        quote = create_quote(self.owner,self.meter.pk,'12000','PURCHASE')
        with self.assertRaises(ValidationError):
            create_payment(self.owner,{'purpose':'PURCHASE','quote_id':str(quote.pk),'terms_hash':quote.terms_hash,
                'client_request_id':str(uuid.uuid4()),'msisdn':'56733123453','accept_test_terms':True,'new_operation':True})

    def test_retry_looks_up_its_own_reference_and_does_not_copy_provider_observations(self):
        original = self.age(self.submit(self.purchase()))
        replacement,_ = retry_checkout(self.owner,original.provider_reference,
            {'client_request_id':str(uuid.uuid4()),'accept_test_terms':True})
        self.assertNotIn('mtn_diagnostics',replacement.sandbox_context)
        self.assertNotIn('mtn_submission_credentials',replacement.sandbox_context)
        self.assertEqual(replacement.sandbox_quote.terms,original.sandbox_quote.terms)
        with patch('mtn_momo.sandbox.requests.post',return_value=self.http({'access_token':'synthetic'})), \
             patch('mtn_momo.sandbox.requests.get',return_value=self.http(self.body(replacement))) as get:
            row,effect = reconcile_sandbox_payment(replacement.pk,status_only=True)
        self.assertTrue(get.call_args.args[0].endswith('/'+str(replacement.provider_reference)))
        self.assertNotEqual(replacement.provider_reference,original.provider_reference)
        self.assertTrue(effect)
        self.settle(original)
        self.assertEqual(EnergyAllocation.objects.count(),1)
        self.assertEqual(EnergyKeypadToken.objects.count(),1)

    def test_legacy_unsupported_payer_can_only_change_on_explicit_new_retry(self):
        from transactions.tests_currency_mapping import legacy_purchase
        original = self.age(legacy_purchase(self.owner, self.meter))
        context = dict(original.sandbox_context)
        context['msisdn'] = '00000000000'  # Unapproved synthetic historical value.
        PaymentIntent.objects.filter(pk=original.pk).update(sandbox_context=context)
        original.refresh_from_db()
        replacement,_ = retry_checkout(self.owner,original.provider_reference,
            {'client_request_id':str(uuid.uuid4()),'accept_test_terms':True,'msisdn':'56733123453'})
        self.assertEqual(replacement.sandbox_context['msisdn'],'56733123453')
        original.refresh_from_db();self.assertEqual(original.sandbox_context['msisdn'],'00000000000')
        self.assertEqual(replacement.sandbox_quote.terms,original.sandbox_quote.terms)
        self.assertEqual(replacement.checkout.root_id,original.checkout.pk)

    def test_unsupported_scenario_is_diagnosed_before_authentication_or_submission(self):
        row = self.purchase()
        context = dict(row.sandbox_context);context['msisdn']='00000000000'
        PaymentIntent.objects.filter(pk=row.pk).update(sandbox_context=context)
        with patch('mtn_momo.sandbox.requests.post') as post:
            row,effect = reconcile_sandbox_payment(row.pk)
        post.assert_not_called();self.assertFalse(effect)
        self.assertEqual(row.reconciliation_error,'MTN_TEST_SCENARIO_UNSUPPORTED')
        self.assertEqual(row.sandbox_context['mtn_diagnostics']['last']['stage'],'SUBMISSION_VALIDATION')
        self.assertEqual(submission_assessment(row)['finding'],'NEVER_SUBMITTED')

    def test_2250_repayment_against_5250_applies_once_across_attempts(self):
        quote = create_quote(self.owner,self.meter.pk,'5000','LOAN')
        loan = apply_loan(self.owner,quote.pk,quote.terms_hash,uuid.uuid4())[0]
        self.assertEqual(loan.outstanding,Decimal('5250'))
        before = EnergyAllocation.objects.count(),EnergyKeypadToken.objects.count()
        original,_ = create_payment(self.owner,{'purpose':'LOAN_REPAYMENT','loan_id':str(loan.pk),
            'amount':'2250','client_request_id':str(uuid.uuid4()),'msisdn':'46733123454','accept_test_terms':True})
        original = self.age(original)
        replacement,_ = retry_checkout(self.owner,original.provider_reference,
            {'client_request_id':str(uuid.uuid4()),'accept_test_terms':True})
        self.settle(replacement);self.settle(original);self.settle(replacement)
        loan.refresh_from_db()
        self.assertEqual(loan.outstanding,Decimal('3000'))
        self.assertEqual(sum(row.applied for row in SandboxUGXSettlement.objects.all()),2250)
        self.assertEqual((EnergyAllocation.objects.count(),EnergyKeypadToken.objects.count()),before)
        self.assertEqual(SandboxSettlement.objects.count(),2)  # Both EUR authorizations retained.

    def test_status_failed_without_optional_money_fields_is_terminal_without_credit(self):
        row = self.submit(self.purchase())
        self.due(row)
        with patch('mtn_momo.sandbox.requests.post',return_value=self.http({'access_token':'synthetic'})), \
             patch('mtn_momo.sandbox.requests.get',return_value=self.http({'status':'FAILED','reason':{'code':'PAYER_NOT_FOUND'}})):
            row,effect = reconcile_sandbox_payment(row.pk)
        self.assertFalse(effect);self.assertEqual(row.status,'FAILED')
        self.assertFalse(EnergyAllocation.objects.exists())

    def test_rotated_api_user_uses_retained_original_credentials_for_status_only(self):
        row = self.submit(self.purchase())
        new = {**CONFIG,'API_USER_ID':str(uuid.uuid4()),'API_KEY':'new-private-key'}
        with override_settings(MTN_SANDBOX_CONFIG=new,MTN_SANDBOX_RECOVERY_CONFIGS=[CONFIG]), \
             patch('mtn_momo.sandbox.requests.post',return_value=self.http({'access_token':'synthetic'})) as post, \
             patch('mtn_momo.sandbox.requests.get',return_value=self.http(self.body(row))):
            row,effect = reconcile_sandbox_payment(row.pk,status_only=True)
        self.assertEqual(post.call_args.kwargs['auth'],(CONFIG['API_USER_ID'],CONFIG['API_KEY']))
        self.assertTrue(effect)
        self.assertEqual(row.sandbox_context['mtn_diagnostics']['status_lookup']['credential_scope'],'RECOVERY_API_USER')

    def test_new_user_404_preserves_unknown_outcome_and_reports_scope_and_provider_code(self):
        row = self.submit(self.purchase())
        new = {**CONFIG,'API_USER_ID':str(uuid.uuid4()),'API_KEY':'new-private-key'}
        with override_settings(MTN_SANDBOX_CONFIG=new,MTN_SANDBOX_RECOVERY_CONFIGS=[]), \
             patch('mtn_momo.sandbox.requests.post',return_value=self.http({'access_token':'synthetic'})), \
             patch('mtn_momo.sandbox.requests.get',return_value=self.http({'statusCode':404,'message':'Resource not found'},404)):
            row,effect = reconcile_sandbox_payment(row.pk,status_only=True,source='scheduled')
        self.assertFalse(effect);self.assertEqual(row.status,'PENDING')
        event = row.sandbox_context['mtn_diagnostics']['status_lookup']
        self.assertEqual((event['http_status'],event['provider_error_code']),(404,'RESOURCE_NOT_FOUND'))
        self.assertEqual(event['credential_scope'],'API_USER_CHANGED_RECOVERY_UNAVAILABLE')
        self.assertEqual(event['source'],'scheduled')
        self.assertEqual(row.sandbox_context['mtn_submission_credentials'],credential_identity(CONFIG))

    def test_bounded_job_submits_then_checks_success_without_customer_or_callback(self):
        row = self.purchase()
        with patch('mtn_momo.sandbox.requests.post',side_effect=[self.http({'access_token':'synthetic'}),
            self.http(status=202),self.http({'access_token':'synthetic'})]), \
             patch('mtn_momo.sandbox.requests.get',return_value=self.http(self.body(row))) as get:
            call_command('reconcile_sandbox_payments',run=True,limit=2,max_seconds=30,follow_seconds=2,stdout=StringIO())
        row.refresh_from_db();self.assertEqual(row.status,'SETTLED')
        self.assertEqual(get.call_count,1)
        self.assertEqual(row.sandbox_context['mtn_diagnostics']['status_lookup']['source'],'scheduled')

    def test_targeted_preview_and_read_only_lookup_do_not_write_or_submit(self):
        row = self.age(self.purchase())
        before = PaymentIntent.objects.values().get(pk=row.pk)
        output = StringIO()
        with patch('mtn_momo.sandbox.requests.post') as post:
            call_command('repair_sandbox_payments',reference=[row.provider_reference],stdout=output)
        post.assert_not_called()
        self.assertEqual(PaymentIntent.objects.values().get(pk=row.pk),before)
        with patch('mtn_momo.sandbox.requests.post',return_value=self.http({'access_token':'synthetic'})), \
             patch('mtn_momo.sandbox.requests.get',return_value=self.http(self.body(row))):
            call_command('repair_sandbox_payments',reference=[row.provider_reference],lookup=True,stdout=StringIO())
        self.assertEqual(PaymentIntent.objects.values().get(pk=row.pk),before)
        with patch('mtn_momo.sandbox.requests.post',return_value=self.http({'access_token':'synthetic'})) as post, \
             patch('mtn_momo.sandbox.requests.get',return_value=self.http(self.body(row))):
            call_command('repair_sandbox_payments',reference=[row.provider_reference],apply=True,stdout=StringIO())
        self.assertTrue(all(call.args[0].endswith('/collection/token/') for call in post.call_args_list))
        self.assertEqual(EnergyAllocation.objects.count(),1)
