from django.urls import path
from mtn_momo.api import MoMoPaymentView, MoMoStatusView, MoMoCallbackView

urlpatterns = [
    path('payments/', MoMoPaymentView.as_view()),
    path('status/<uuid:reference_id>/', MoMoStatusView.as_view()),
    path('callback/', MoMoCallbackView.as_view()),
]
