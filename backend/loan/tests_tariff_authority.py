"""Admin authority and independent decimal oracles; isolated synthetic accounts."""
from decimal import Decimal, ROUND_HALF_EVEN
from datetime import timedelta
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import uuid
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from loan.api.serializers import ElectricityTariffSerializer
from loan.demo_tariffs import price_from_snapshot, pricing_inputs
from loan.models import ElectricityTariff, TariffBlock
from loan.sandbox_service import create_quote, apply_loan
from transactions.sandbox_payments import create_payment
from transactions.tests_demo_payments import DEMO, Fixtures
from utils.billing import calculate_bill_for_units, get_active_domestic_tariff, TariffConfigurationError, calculate_units_from_payment

D = Decimal

@override_settings(**DEMO)
class TariffAuthorityTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.tariff = ElectricityTariff.objects.get(tariff_code='DEMO-FIXTURE')
        self.tariff.vat_percent = D('18'); self.tariff.service_charge = D('3360'); self.tariff.save()
        self.tariff.blocks.all().delete()
        TariffBlock.objects.create(tariff=self.tariff, block_order=1, min_units=0, max_units=15,
            rate_per_unit=250, is_lifeline_block=True, non_lifeline_rate=D('756.20'))
        TariffBlock.objects.create(tariff=self.tariff, block_order=2, min_units=16, max_units=80, rate_per_unit=D('756.20'))
        TariffBlock.objects.create(tariff=self.tariff, block_order=3, min_units=81, max_units=150, rate_per_unit=D('412'))
        TariffBlock.objects.create(tariff=self.tariff, block_order=4, min_units=151, max_units=None, rate_per_unit=D('756'))

    def oracle(self, units, prior, eligible, service):
        # Independent piecewise cost; no call into the billing implementation.
        boundaries = [(D(15), D(250) if eligible else D('756.20')), (D(80), D('756.20')), (D(150), D(412)), (None, D(756))]
        position, remaining, energy = prior, units, D(0)
        for end, rate in boundaries:
            available = remaining if end is None else max(D(0), end-position)
            take = min(remaining, available)
            energy += take * rate; position += take; remaining -= take
        energy = energy.quantize(D('.01'), rounding=ROUND_HALF_EVEN)
        subtotal = energy+service
        return subtotal+(subtotal*D('.18')).quantize(D('.01'), rounding=ROUND_HALF_EVEN)

    def test_independent_math_and_maximal_energy_across_every_boundary(self):
        original = pricing_inputs(self.owner)
        for prior in ['0','14.99','15','79.99','80','149.99','150','200']:
            for eligible in [True,False]:
                inputs = {**original, 'monthly_purchased_kwh':prior, 'lifeline_eligible':eligible}
                for amount in ['5000','8390','10000','20000','37500','1000000']:
                    units,billed,residual,_ = price_from_snapshot(D(amount), inputs)
                    service = D(3360) if D(prior)==0 else D(0)
                    self.assertEqual(billed,self.oracle(units,D(prior),eligible,service))
                    self.assertEqual(billed+residual,D(amount))
                    self.assertLessEqual(billed,D(amount))
                    self.assertGreater(self.oracle(units+D('.01'),D(prior),eligible,service),D(amount))

    def test_same_amount_same_context_purchase_and_loan_match_and_export_real_quotes(self):
        rows=[]
        for amount,units,billed,residual in [('5000','3.50','4997.30','2.70'),('8390','15.00','8389.80','0.20'),('10000','16.80','9995.97','4.03')]:
            purchase=create_quote(self.owner,self.meter.pk,amount,'PURCHASE')
            loan=create_quote(self.owner,self.meter.pk,amount,'LOAN')
            for key in ['energy_kwh','billed','residual','pricing']:
                self.assertEqual(purchase.terms[key],loan.terms[key])
            self.assertEqual(tuple(D(purchase.terms[key]) for key in ['energy_kwh','billed','residual']),tuple(map(D,[units,billed,residual])))
            self.assertEqual(D(loan.terms['total_due']),D(amount)+D(loan.terms['interest'])+D(loan.terms['fee']))
            rows.append({'amount':amount,'purchase':purchase.terms,'loan':loan.terms})
        if os.environ.get('TARIFF_FIXTURE_EXPORT'):
            Path(os.environ['TARIFF_FIXTURE_EXPORT']).write_text(json.dumps({'scope':'Synthetic backend quotes; not live tariffs','rows':rows},indent=2))

    def test_admin_rate_change_stales_both_quotes_and_new_quotes_match(self):
        quotes=[create_quote(self.owner,self.meter.pk,'10000',purpose) for purpose in ['PURCHASE','LOAN']]
        serializer=ElectricityTariffSerializer(self.tariff,data={'service_charge':'0'},partial=True)
        serializer.is_valid(raise_exception=True);serializer.save()
        with self.assertRaises(ValidationError):create_payment(self.owner,{'purpose':'PURCHASE','quote_id':str(quotes[0].pk),'terms_hash':quotes[0].terms_hash,'accept_test_terms':True,'client_request_id':str(uuid.uuid4())})
        with self.assertRaises(ValidationError):apply_loan(self.owner,quotes[1].pk,quotes[1].terms_hash,uuid.uuid4())
        new=[create_quote(self.owner,self.meter.pk,'10000',p).terms for p in ['PURCHASE','LOAN']]
        self.assertEqual(new[0]['pricing'],new[1]['pricing']);self.assertEqual(new[0]['energy_kwh'],new[1]['energy_kwh'])
        self.assertNotEqual(new[0]['energy_kwh'],quotes[0].terms['energy_kwh'])

    def test_admin_rejects_gaps_overlaps_bad_rates_and_invalid_dates_atomically(self):
        blocks=list(self.tariff.blocks.values('id','min_units','max_units','rate_per_unit','block_order','is_lifeline_block','non_lifeline_rate','block_name'))
        invalid=[]
        for key,value in [('min_units',17),('rate_per_unit','0'),('block_order',1)]:
            changed=[dict(row) for row in blocks];changed[1][key]=value;invalid.append({'blocks':changed})
        changed=[dict(row) for row in blocks];changed[-1]['max_units']=200;invalid.append({'blocks':changed})
        invalid += [{'service_charge':'-1'}, {'blocks':[]}, {'effective_from':'2026-12-05','effective_to':'2026-12-04'}]
        for data in invalid:
            serializer=ElectricityTariffSerializer(self.tariff,data=data,partial=True)
            self.assertFalse(serializer.is_valid(),data)
        self.tariff.refresh_from_db();self.assertEqual(self.tariff.service_charge,D(3360));self.assertEqual(self.tariff.blocks.count(),4)

    def test_missing_expired_future_and_ambiguous_tariffs_cannot_issue_quotes(self):
        today=timezone.localdate()
        for changes in [{'is_active':False},{'effective_from':today+timedelta(days=1)},{'effective_to':today-timedelta(days=1)}]:
            ElectricityTariff.objects.filter(pk=self.tariff.pk).update(**changes)
            self.assertIsNone(get_active_domestic_tariff())
            for purpose in ['PURCHASE','LOAN']:
                with self.assertRaises(ValidationError):create_quote(self.owner,self.meter.pk,'10000',purpose)
            ElectricityTariff.objects.filter(pk=self.tariff.pk).update(is_active=True,effective_from=None,effective_to=None)
        with self.assertRaises(TariffConfigurationError):calculate_units_from_payment(D(10000),self.owner,strict=True,apply_deductions=False)

    @override_settings(HOSTED_TARIFF_ADMIN_ENABLED=True)
    def test_only_admin_can_change_tariff_and_next_quotes_use_the_saved_change(self):
        from accounts.models import User
        path=f'/api/v1/admin/tariffs/{self.tariff.pk}/'
        denied=self.client.put(path,{'service_charge':'0'},format='json',**self.headers)
        self.assertEqual(denied.status_code,403)
        admin=User.objects.create_user(email='tariff-admin@example.invalid',password='test-only',user_role=User.ADMIN,is_staff=True)
        self.client.force_authenticate(admin)
        updated=self.client.put(path,{'service_charge':'0'},format='json',**self.headers)
        self.assertEqual(updated.status_code,200,updated.data)
        self.assertEqual(D(pricing_inputs(self.owner)['tariff']['service_charge']),0)
        for purpose in ['PURCHASE','LOAN']:
            quote=create_quote(self.owner,self.meter.pk,'5000',purpose)
            self.assertGreater(D(quote.terms['energy_kwh']),D('3.50'))

    def test_invalid_activation_keeps_working_schedule(self):
        from loan.tariff_utils import activate_tariff,TariffActivationError
        invalid=ElectricityTariff.objects.create(tariff_code='INCOMPLETE',tariff_name='Invalid fixture',tariff_type='DOMESTIC',voltage_level='LV',is_active=False)
        with self.assertRaises(TariffActivationError):activate_tariff(invalid)
        self.tariff.refresh_from_db();self.assertTrue(self.tariff.is_active)

    @override_settings(HOSTED_TARIFF_ADMIN_ENABLED=False)
    def test_testing_host_still_blocks_tariff_writes_without_explicit_opt_in(self):
        from django.conf import settings
        if not getattr(settings, 'ALWAYSDATA_TESTING', False):
            self.skipTest('Hosting protection is specific to the testing profile')
        response=self.client.put(f'/api/v1/admin/tariffs/{self.tariff.pk}/',{'service_charge':'0'},format='json',**self.headers)
        self.assertEqual(response.status_code,503)
        self.tariff.refresh_from_db();self.assertEqual(self.tariff.service_charge,D(3360))

    @override_settings(ALWAYSDATA_TESTING=False)
    def test_core_disbursement_cannot_fallback_if_admin_schedule_becomes_incomplete(self):
        from loan.models import LoanApplication, LoanDisbursement
        from loan.services import disburse_loan, LoanOperationError
        from meter.models import Meter, EnergyAllocation
        meter=Meter.objects.create(user=self.owner,meter_no='TARIFF-CORE',architecture='AMI')
        loan=LoanApplication.objects.create(user=self.owner,intended_meter=meter,purpose='Electricity',
            amount_requested=10000,amount_approved=10000,interest_rate=0,tenure_months=1,status='APPROVED',tariff=self.tariff)
        self.tariff.blocks.filter(block_order=4).delete()
        with self.assertRaisesRegex(LoanOperationError,'Admin tariff unavailable'):
            disburse_loan(self.owner,loan.pk,meter_no=meter.meter_no)
        self.assertFalse(LoanDisbursement.objects.filter(loan_application=loan).exists())
        self.assertFalse(EnergyAllocation.objects.filter(meter=meter).exists())
