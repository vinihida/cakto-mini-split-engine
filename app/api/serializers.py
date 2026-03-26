from __future__ import annotations

from decimal import Decimal

from rest_framework import serializers


class SplitItemInputSerializer(serializers.Serializer):
    recipient_id = serializers.CharField(max_length=64)
    role = serializers.CharField(max_length=32)
    percent = serializers.IntegerField(min_value=1, max_value=100)


class PaymentCaptureRequestSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=20, decimal_places=2)
    currency = serializers.CharField(max_length=3)
    payment_method = serializers.ChoiceField(choices=["pix", "card"])
    installments = serializers.IntegerField(required=False, allow_null=True, min_value=1, max_value=12)
    splits = serializers.ListField(min_length=1, max_length=5, child=SplitItemInputSerializer())

    def validate_currency(self, value: str) -> str:
        if value != "BRL":
            raise serializers.ValidationError("currency_not_supported")
        return value

    def validate_amount(self, value: Decimal) -> Decimal:
        if value <= 0:
            raise serializers.ValidationError("amount_must_be_positive")
        return value

    def validate(self, attrs: dict) -> dict:
        payment_method = attrs["payment_method"]
        installments = attrs.get("installments")
        splits = attrs["splits"]

        percent_sum = sum(int(x["percent"]) for x in splits)
        if percent_sum != 100:
            raise serializers.ValidationError({"splits": "percent_sum_must_equal_100"})

        if payment_method == "pix":
            if installments is None:
                attrs["installments"] = 1
            else:
                if int(installments) != 1:
                    raise serializers.ValidationError({"installments": "pix_requires_installments_1"})
        else:
            if installments is None:
                raise serializers.ValidationError({"installments": "card_requires_installments"})

        return attrs


class SplitItemOutputSerializer(serializers.Serializer):
    recipient_id = serializers.CharField(max_length=64)
    role = serializers.CharField(max_length=32)
    amount = serializers.DecimalField(max_digits=20, decimal_places=2)


class OutboxEventOutputSerializer(serializers.Serializer):
    type = serializers.CharField(max_length=64)
    status = serializers.ChoiceField(choices=["pending", "published"])


class PaymentCapturedResponseSerializer(serializers.Serializer):
    payment_id = serializers.CharField(max_length=32)
    status = serializers.CharField(max_length=20)
    gross_amount = serializers.DecimalField(max_digits=20, decimal_places=2)
    platform_fee_amount = serializers.DecimalField(max_digits=20, decimal_places=2)
    net_amount = serializers.DecimalField(max_digits=20, decimal_places=2)
    receivables = serializers.ListField(min_length=1, child=SplitItemOutputSerializer())
    outbox_event = OutboxEventOutputSerializer()


class PaymentQuoteResponseSerializer(serializers.Serializer):
    status = serializers.CharField(max_length=20)
    gross_amount = serializers.DecimalField(max_digits=20, decimal_places=2)
    platform_fee_amount = serializers.DecimalField(max_digits=20, decimal_places=2)
    net_amount = serializers.DecimalField(max_digits=20, decimal_places=2)
    receivables = serializers.ListField(min_length=1, child=SplitItemOutputSerializer())
    outbox_event = OutboxEventOutputSerializer()

