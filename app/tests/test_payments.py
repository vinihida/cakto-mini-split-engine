from __future__ import annotations

from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from app.models import IdempotencyKey, LedgerEntry, OutboxEvent, Payment


@pytest.mark.django_db
def test_pix_fee_zero_split_100_exact():
    client = APIClient()

    payload = {
        "amount": "297.00",
        "currency": "BRL",
        "payment_method": "pix",
        "installments": 1,
        "splits": [{"recipient_id": "producer_1", "role": "producer", "percent": 100}],
    }

    resp = client.post(
        "/api/v1/payments",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="idem_pix_1",
    )

    assert resp.status_code == 200
    data = resp.data

    assert Decimal(data["platform_fee_amount"]) == Decimal("0.00")
    assert Decimal(data["gross_amount"]) == Decimal("297.00")
    assert Decimal(data["net_amount"]) == Decimal("297.00")
    assert data["receivables"] == [
        {"recipient_id": "producer_1", "role": "producer", "amount": "297.00"}
    ]
    assert data["outbox_event"]["type"] == "payment_captured"
    assert data["outbox_event"]["status"] == "pending"

    assert Payment.objects.count() == 1
    payment = Payment.objects.first()
    assert LedgerEntry.objects.filter(payment=payment).count() == 1
    assert OutboxEvent.objects.filter(payment=payment).count() == 1

    idempo = IdempotencyKey.objects.get(key="idem_pix_1")
    assert idempo.payment.payment_id == payment.payment_id


@pytest.mark.django_db
def test_card_3x_split_70_30_sum_matches_net():
    client = APIClient()

    payload = {
        "amount": "300.00",
        "currency": "BRL",
        "payment_method": "card",
        "installments": 3,
        "splits": [
            {"recipient_id": "producer_1", "role": "producer", "percent": 70},
            {"recipient_id": "affiliate_9", "role": "affiliate", "percent": 30},
        ],
    }

    resp = client.post(
        "/api/v1/payments",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="idem_card_3x_1",
    )

    assert resp.status_code == 200
    data = resp.data

    assert Decimal(data["platform_fee_amount"]) == Decimal("26.97")
    assert Decimal(data["net_amount"]) == Decimal("273.03")

    assert data["receivables"] == [
        {"recipient_id": "producer_1", "role": "producer", "amount": "191.12"},
        {"recipient_id": "affiliate_9", "role": "affiliate", "amount": "81.91"},
    ]

    assert sum(Decimal(x["amount"]) for x in data["receivables"]) == Decimal(data["net_amount"])


@pytest.mark.django_db
def test_split_rounding_one_cent_allocated_deterministically():
    client = APIClient()

    payload = {
        "amount": "100.00",
        "currency": "BRL",
        "payment_method": "card",
        "installments": 2,
        "splits": [
            {"recipient_id": "r_33", "role": "producer", "percent": 33},
            {"recipient_id": "r_67", "role": "affiliate", "percent": 67},
        ],
    }

    resp = client.post(
        "/api/v1/payments",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="idem_round_1",
    )

    assert resp.status_code == 200
    data = resp.data

    assert Decimal(data["platform_fee_amount"]) == Decimal("6.99")
    assert Decimal(data["net_amount"]) == Decimal("93.01")
    assert data["receivables"] == [
        {"recipient_id": "r_33", "role": "producer", "amount": "30.69"},
        {"recipient_id": "r_67", "role": "affiliate", "amount": "62.32"},
    ]
    assert sum(Decimal(x["amount"]) for x in data["receivables"]) == Decimal(data["net_amount"])


@pytest.mark.django_db
def test_idempotency_same_key_same_payload_does_not_duplicate():
    client = APIClient()

    payload = {
        "amount": "50.00",
        "currency": "BRL",
        "payment_method": "card",
        "installments": 1,
        "splits": [{"recipient_id": "producer_1", "role": "producer", "percent": 100}],
    }

    resp1 = client.post(
        "/api/v1/payments",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="idem_same_1",
    )
    resp2 = client.post(
        "/api/v1/payments",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="idem_same_1",
    )

    assert resp1.status_code == 200
    assert resp2.status_code == 200
    assert resp1.data["payment_id"] == resp2.data["payment_id"]

    assert Payment.objects.count() == 1
    assert LedgerEntry.objects.count() == 1
    assert OutboxEvent.objects.count() == 1


@pytest.mark.django_db
def test_idempotency_same_key_different_payload_returns_conflict():
    client = APIClient()

    payload_ok = {
        "amount": "50.00",
        "currency": "BRL",
        "payment_method": "card",
        "installments": 1,
        "splits": [{"recipient_id": "producer_1", "role": "producer", "percent": 100}],
    }

    payload_conflict = {
        **payload_ok,
        "amount": "51.00",
    }

    resp1 = client.post(
        "/api/v1/payments",
        payload_ok,
        format="json",
        HTTP_IDEMPOTENCY_KEY="idem_conflict_1",
    )
    resp2 = client.post(
        "/api/v1/payments",
        payload_conflict,
        format="json",
        HTTP_IDEMPOTENCY_KEY="idem_conflict_1",
    )

    assert resp1.status_code == 200
    assert resp2.status_code == 409
    assert Payment.objects.count() == 1

