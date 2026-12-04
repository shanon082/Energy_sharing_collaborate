"""Unknown historical references have a finite automatic budget, not an outcome."""
from datetime import timedelta
from io import StringIO
import uuid
from unittest.mock import patch

from django.core.management import call_command
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from loan.sandbox_service import create_quote

from meter.models import EnergyAllocation, EnergyKeypadToken
from meter.tests_mtn_device import MTNFixture
from mtn_momo.provenance import submission_assessment
from transactions.models import PaymentIntent, SandboxSettlement
from transactions.checkouts import retry_checkout
from transactions.sandbox_payments import create_payment, reconcile_sandbox_payment, receipt
from transactions.reconciliation_policy import hold_historical_unknowns, review_info
from transactions.tests_ugx_authorization import MAPPING


@override_settings(**MAPPING)
class HistoricalUnknownTests(MTNFixture, TransactionTestCase):
    def purchase(self, amount='10000', meter=None):
        quote = create_quote(self.owner, (meter or self.meter).pk, amount, 'PURCHASE')
        return create_payment(self.owner, {'purpose':'PURCHASE','quote_id':str(quote.pk),
            'terms_hash':quote.terms_hash,'client_request_id':str(uuid.uuid4()),'accept_test_terms':True,
            'new_operation':True,'msisdn':'46733123454'})[0]

    def unknown(self, row, attempts=230, age=86400, http=404, status='UNKNOWN'):
        context = dict(row.sandbox_context)
        context['mtn_diagnostics'] = {'status_lookup': {'http_status': http, 'provider_status': status,
            'stage': 'STATUS_LOOKUP', 'credential_scope': 'LEGACY_PROVENANCE_UNKNOWN'}}
        PaymentIntent.objects.filter(pk=row.pk).update(sandbox_context=context, reconcile_attempts=attempts,
            initiated_at=timezone.now()-timedelta(seconds=age), submission_state='OUTCOME_UNKNOWN',
            reconcile_after=timezone.now()-timedelta(seconds=1))
        return PaymentIntent.objects.get(pk=row.pk)

    def test_230_attempts_are_held_without_another_lookup_or_financial_effect(self):
        row = self.unknown(self.purchase())
        with patch('transactions.sandbox_payments.MTNSandbox') as adapter:
            result, applied = reconcile_sandbox_payment(row.pk)
        adapter.assert_not_called();self.assertFalse(applied)
        self.assertEqual(result.reconcile_attempts, 230)
        self.assertEqual(result.status,'PENDING')
        self.assertEqual(receipt(result)['reconciliation']['state'],'REVIEW_REQUIRED')
        self.assertEqual(receipt(result)['checkout']['message'],'Cancelled — confirmation timeout')
        self.assertFalse(EnergyAllocation.objects.exists());self.assertFalse(SandboxSettlement.objects.exists())

    def test_six_old_references_do_not_consume_a_new_payment_batch(self):
        old = []
        for _ in range(6):
            old.append(self.unknown(self.purchase()))
        fresh = self.purchase()
        output=StringIO()
        with patch('transactions.sandbox_payments.MTNSandbox') as adapter:
            adapter.return_value.initiate.return_value='ACCEPTED'
            call_command('reconcile_sandbox_payments',run=True,limit=6,max_seconds=50,stdout=output)
        self.assertEqual(adapter.return_value.initiate.call_count,1)
        adapter.return_value.status.assert_not_called()
        self.assertEqual(adapter.return_value.initiate.call_args.args[0].pk,fresh.pk)
        for row in old:
            row.refresh_from_db();self.assertEqual(row.reconcile_attempts,230)
            self.assertEqual(review_info(row)['state'],'REVIEW_REQUIRED')

    def test_explicit_status_only_recovery_can_settle_a_held_reference_once(self):
        row = self.unknown(self.purchase());hold_historical_unknowns()
        with patch('transactions.sandbox_payments.MTNSandbox') as adapter:
            adapter.return_value.status.return_value=self.evidence(row)
            result,applied=reconcile_sandbox_payment(row.pk,status_only=True,source='operator')
        adapter.return_value.initiate.assert_not_called();self.assertTrue(applied)
        self.assertEqual(result.status,'SETTLED');self.assertEqual(review_info(result)['state'],'RESOLVED')
        self.settle(result)
        self.assertEqual(EnergyAllocation.objects.count(),1);self.assertEqual(EnergyKeypadToken.objects.count(),1)

    def test_pending_200_active_checkout_and_under_budget_are_not_held(self):
        row=self.purchase()
        for values in [{'http':200,'status':'PENDING'},{'age':299},{'attempts':11}]:
            row=self.unknown(row,**values)
            self.assertEqual(hold_historical_unknowns(),[])
            self.assertEqual(review_info(row)['state'],'AUTOMATIC')

    def test_retry_preserves_operation_but_does_not_inherit_the_hold(self):
        row=self.unknown(self.purchase());hold_historical_unknowns();row.refresh_from_db()
        new,_=retry_checkout(self.owner,row.provider_reference,{'client_request_id':str(uuid.uuid4()),
            'accept_test_terms':True,'msisdn':'56733123453'})
        self.assertNotIn('mtn_reconciliation_review',new.sandbox_context)
        self.assertEqual(new.checkout.root_id,row.checkout.pk)
        self.assertEqual(new.sandbox_quote.terms,row.sandbox_quote.terms)
        self.assertEqual(review_info(new)['state'],'AUTOMATIC')

    def test_dry_run_does_not_hold_or_call_mtn_and_404_cannot_prove_submission(self):
        row=self.unknown(self.purchase());before=PaymentIntent.objects.values().get(pk=row.pk)
        with patch('transactions.sandbox_payments.MTNSandbox') as adapter:
            call_command('reconcile_sandbox_payments',stdout=StringIO())
        adapter.assert_not_called();self.assertEqual(PaymentIntent.objects.values().get(pk=row.pk),before)
        self.assertEqual(submission_assessment(row)['finding'],'UNKNOWN')
        self.assertEqual(submission_assessment(row)['original_credential_scope'],'UNKNOWN')
