from django.urls import path

from app.api.views import CheckoutQuoteView, PaymentsView


urlpatterns = [
    path("payments", PaymentsView.as_view(), name="payments"),
    path("checkout/quote", CheckoutQuoteView.as_view(), name="checkout_quote"),
]

