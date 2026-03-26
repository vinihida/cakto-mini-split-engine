from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from app.api.serializers import (
    PaymentCaptureRequestSerializer,
    PaymentCapturedResponseSerializer,
    PaymentQuoteResponseSerializer,
)
from app.models import IdempotencyKey, LedgerEntry, OutboxEvent, Payment
from app.services.split_calculator import SplitInput, calculate_quote


def _normalize_payload_for_hash(validated: dict) -> dict:
    amount: Decimal = validated["amount"]
    amount_str = amount.quantize(Decimal("0.01")).to_eng_string()

    splits = [
        {"recipient_id": s["recipient_id"], "role": s["role"], "percent": int(s["percent"])}
        for s in validated["splits"]
    ]

    return {
        "amount": amount_str,
        "currency": validated["currency"],
        "payment_method": validated["payment_method"],
        "installments": validated["installments"],
        "splits": splits,
    }


def _payload_hash(normalized_payload: dict) -> str:
    canonical = json.dumps(normalized_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _build_payment_response(payment: Payment) -> dict:
    ledger = list(payment.ledger_entries.order_by("sequence").all())
    outbox = get_object_or_404(OutboxEvent, payment=payment, type=OutboxEvent.TYPE_PAYMENT_CAPTURED)

    return {
        "payment_id": payment.payment_id,
        "status": payment.status,
        "gross_amount": payment.gross_amount,
        "platform_fee_amount": payment.platform_fee_amount,
        "net_amount": payment.net_amount,
        "receivables": [
            {
                "recipient_id": e.recipient_id,
                "role": e.role,
                "amount": e.amount,
            }
            for e in ledger
        ],
        "outbox_event": {"type": outbox.type, "status": outbox.status},
    }


class PaymentsView(APIView):
    def post(self, request):
        idempotency_key = request.headers.get("Idempotency-Key")
        if not idempotency_key:
            return Response({"detail": "missing_idempotency_key"}, status=status.HTTP_400_BAD_REQUEST)

        serializer = PaymentCaptureRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        normalized = _normalize_payload_for_hash(validated)
        payload_hash = _payload_hash(normalized)

        with transaction.atomic():
            idempo = (
                IdempotencyKey.objects.select_for_update()
                .select_related("payment")
                .filter(key=idempotency_key)
                .first()
            )
            if idempo is None:
                try:
                    with transaction.atomic():
                        IdempotencyKey.objects.create(key=idempotency_key, payload_hash=payload_hash)
                except IntegrityError:
                    pass
                idempo = (
                    IdempotencyKey.objects.select_for_update()
                    .select_related("payment")
                    .get(key=idempotency_key)
                )

            if idempo.payload_hash != payload_hash:
                return Response(
                    {"detail": "idempotency_key_payload_mismatch"},
                    status=status.HTTP_409_CONFLICT,
                )

            if idempo.payment_id:
                return Response(
                    PaymentCapturedResponseSerializer(_build_payment_response(idempo.payment)).data
                )

            splits_inputs = [
                SplitInput(
                    recipient_id=s["recipient_id"],
                    role=s["role"],
                    percent=int(s["percent"]),
                )
                for s in validated["splits"]
            ]

            quote = calculate_quote(
                amount=validated["amount"],
                currency=validated["currency"],
                payment_method=validated["payment_method"],
                installments=validated["installments"],
                splits=splits_inputs,
            )

            payment = Payment.objects.create(
                status=Payment.STATUS_CAPTURED,
                gross_amount=quote["gross_amount"],
                platform_fee_amount=quote["platform_fee_amount"],
                net_amount=quote["net_amount"],
                payment_method=validated["payment_method"],
                installments=validated["installments"],
                currency=validated["currency"],
            )

            ledger_entries = []
            for idx, r in enumerate(quote["receivables"]):
                ledger_entries.append(
                    LedgerEntry(
                        payment=payment,
                        sequence=idx,
                        recipient_id=r["recipient_id"],
                        role=r["role"],
                        amount=r["amount"],
                    )
                )
            LedgerEntry.objects.bulk_create(ledger_entries)

            outbox_event = OutboxEvent.objects.create(
                payment=payment,
                type=OutboxEvent.TYPE_PAYMENT_CAPTURED,
                status=OutboxEvent.STATUS_PENDING,
                payload={
                    "payment_id": payment.payment_id,
                    "gross_amount": str(quote["gross_amount"]),
                    "platform_fee_amount": str(quote["platform_fee_amount"]),
                    "net_amount": str(quote["net_amount"]),
                    "receivables": [
                        {
                            "recipient_id": r["recipient_id"],
                            "role": r["role"],
                            "amount": str(r["amount"]),
                        }
                        for r in quote["receivables"]
                    ],
                    "idempotency_key": idempotency_key,
                },
            )

            _ = outbox_event

            idempo.payment = payment
            idempo.save(update_fields=["payment"])

            return Response(PaymentCapturedResponseSerializer(_build_payment_response(payment)).data)


class CheckoutQuoteView(APIView):
    def post(self, request):
        serializer = PaymentCaptureRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        splits_inputs = [
            SplitInput(
                recipient_id=s["recipient_id"],
                role=s["role"],
                percent=int(s["percent"]),
            )
            for s in validated["splits"]
        ]

        quote = calculate_quote(
            amount=validated["amount"],
            currency=validated["currency"],
            payment_method=validated["payment_method"],
            installments=validated["installments"],
            splits=splits_inputs,
        )

        response = {
            "status": "captured",
            "gross_amount": quote["gross_amount"],
            "platform_fee_amount": quote["platform_fee_amount"],
            "net_amount": quote["net_amount"],
            "receivables": quote["receivables"],
            "outbox_event": {"type": OutboxEvent.TYPE_PAYMENT_CAPTURED, "status": OutboxEvent.STATUS_PENDING},
        }
        return Response(PaymentQuoteResponseSerializer(response).data)

