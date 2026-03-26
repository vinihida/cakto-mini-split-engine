from decimal import Decimal

import pytest
from django.core.management import call_command

from app.models import OutboxEvent, Payment


@pytest.mark.django_db
def test_publish_outbox_marks_pending_as_published():
    payment = Payment.objects.create(
        status=Payment.STATUS_CAPTURED,
        gross_amount=Decimal("10.00"),
        platform_fee_amount=Decimal("0.00"),
        net_amount=Decimal("10.00"),
        payment_method=Payment.PAYMENT_METHOD_PIX,
        installments=1,
        currency="BRL",
    )
    ev = OutboxEvent.objects.create(
        payment=payment,
        type=OutboxEvent.TYPE_PAYMENT_CAPTURED,
        status=OutboxEvent.STATUS_PENDING,
        payload={"payment_id": payment.payment_id},
    )

    call_command("publish_outbox", limit=10)

    ev.refresh_from_db()
    assert ev.status == OutboxEvent.STATUS_PUBLISHED
    assert ev.published_at is not None
