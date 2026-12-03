"""Admin-owned VAT data, exact maths and immutable accepted prices; synthetic DB only."""
from decimal import Decimal
from unittest.mock import patch
import uuid
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from rest_framework.exceptions import ValidationError
from accounts.models import User
from loan.api.serializers import ElectricityTariffSerializer
from loan.models import ElectricityTariff, TariffBlock
from loan.sandbox_service import create_quote, apply_loan
from loan.demo_tariffs import pricing_inputs
from transactions.tests_demo_payments import Fixtures, DEMO
from transactions.sandbox_payments import create_payment, receipt
from utils.billing import calculate_units_from_payment, tariff_vat_rate

D=Decimal

@override_settings(**DEMO)
class AdminVATTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.tariff=ElectricityTariff.objects.get(tariff_code='DEMO-FIXTURE')

    def update_vat(self, value):
        serializer=ElectricityTariffSerializer(self.tariff,data={'vat_percent':value},partial=True)
        serializer.is_valid(raise_exception=True)
        self.tariff=serializer.save()

    def test_existing_default_and_admin_percent_conversion(self):
        # This fixture deliberately sets zero VAT; new ordinary tariffs keep the previous 18% default.
        self.assertEqual(ElectricityTariff(tariff_code='UNSAVED').vat_percent,D(18))
        self.update_vat('7.50')
        self.assertEqual(tariff_vat_rate(self.tariff),D('.075'))
        self.assertEqual(D(pricing_inputs(self.owner)['vat_rate']),D('.075'))

    def test_exact_vat_math_purchase_loan_and_core_all_use_admin_data(self):
        cases=[('0','10.00','10000.00','0.00'),('18','8.47','9994.60','1524.60'),('20','8.33','9996.00','1666.00'),('7.50','9.30','9997.50','697.50')]
        for percent,units,billed,vat in cases:
            self.update_vat(percent)
            purchase=create_quote(self.owner,self.meter.pk,'10000','PURCHASE')
            loan=create_quote(self.owner,self.meter.pk,'10000','LOAN')
            for q in [purchase,loan]:
                self.assertEqual(D(q.terms['energy_kwh']),D(units))
                self.assertEqual(D(q.terms['billed']),D(billed))
                self.assertEqual(D(q.terms['pricing']['breakdown']['vat']),D(vat))
                self.assertEqual(D(q.terms['billed'])+D(q.terms['residual']),D(10000))
            core_units,core_bill=calculate_units_from_payment(D(10000),self.owner,tariff=self.tariff,strict=True,apply_deductions=False)
            self.assertEqual(core_units,D(units));self.assertEqual(core_bill.total,D(billed))

    def test_code_constant_cannot_override_configured_vat(self):
        self.update_vat('20')
        with patch('utils.billing.VAT_RATE',D('.99')):
            quote=create_quote(self.owner,self.meter.pk,'10000','PURCHASE')
            self.assertEqual(D(quote.terms['pricing']['inputs']['vat_rate']),D('.20'))
            self.assertEqual(D(quote.terms['billed']),D('9996.00'))

    def test_changed_vat_invalidates_unused_quotes_but_pending_settles_at_saved_rate(self):
        self.update_vat('18')
        purchase=create_quote(self.owner,self.meter.pk,'10000','PURCHASE')
        loan=create_quote(self.owner,self.meter.pk,'10000','LOAN')
        accepted=create_quote(self.owner,self.meter.pk,'10000','PURCHASE')
        payment=create_payment(self.owner,{'purpose':'PURCHASE','quote_id':str(accepted.pk),'terms_hash':accepted.terms_hash,'accept_test_terms':True,'client_request_id':str(uuid.uuid4())})[0]
        self.update_vat('20')
        with self.assertRaises(ValidationError):
            create_payment(self.owner,{'purpose':'PURCHASE','quote_id':str(purchase.pk),'terms_hash':purchase.terms_hash,'accept_test_terms':True,'client_request_id':str(uuid.uuid4())})
        with self.assertRaises(ValidationError):apply_loan(self.owner,loan.pk,loan.terms_hash,uuid.uuid4())
        self.settle(payment);payment.refresh_from_db()
        saved=receipt(payment)
        self.assertEqual(D(saved['pricing']['inputs']['vat_rate']),D('.18'))
        self.assertEqual(D(saved['billed']),D('9994.60'))
        self.assertEqual(payment.energy_allocation.amount_kwh,D('8.47'))

    @override_settings(HOSTED_TARIFF_ADMIN_ENABLED=True)
    def test_only_admin_can_update_vat(self):
        path=f'/api/v1/admin/tariffs/{self.tariff.pk}/'
        for role in [User.CLIENT,User.OPERATOR]:
            if role==User.CLIENT:user=self.owner
            else:user=User.objects.create_user(email='vat-operator@example.invalid',password='test-only',user_role=role,is_staff=True)
            self.client.force_authenticate(user)
            self.assertEqual(self.client.put(path,{'vat_percent':'20'},format='json',**self.headers).status_code,403)
        admin=User.objects.create_user(email='vat-admin@example.invalid',password='test-only',user_role=User.ADMIN,is_staff=True)
        self.client.force_authenticate(admin)
        response=self.client.put(path,{'vat_percent':'20'},format='json',**self.headers)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(D(response.data['vat_percent']),D(20))

    def test_invalid_vat_is_rejected_by_api_and_database(self):
        for value in ['-0.01','100.01','NaN','Infinity','18.001','',None]:
            serializer=ElectricityTariffSerializer(self.tariff,data={'vat_percent':value},partial=True)
            self.assertFalse(serializer.is_valid(),value)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():ElectricityTariff.objects.filter(pk=self.tariff.pk).update(vat_percent=101)
        self.tariff.refresh_from_db();self.assertEqual(self.tariff.vat_percent,D(0))
