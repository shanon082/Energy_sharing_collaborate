"""Compatibility names for the canonical provider-verified repayment views."""
from transactions.api.payment_views import VerifiedLoanRepaymentView, VerifiedLoanPaymentStatusView

MoMoPaymentView = VerifiedLoanRepaymentView
ActiveMoMoPaymentView = VerifiedLoanRepaymentView
PaymentStatusView = VerifiedLoanPaymentStatusView
