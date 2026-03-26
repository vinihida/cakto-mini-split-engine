from __future__ import annotations

import uuid

from django.db import models


class IdempotencyKey(models.Model):
    """
    Registra Idempotency-Key -> payload hash -> Payment associado.
    Assim, requests repetidos podem retornar exatamente o mesmo resultado sem duplicar registros.
    """

    key = models.CharField(max_length=255, unique=True)
    payload_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    payment = models.OneToOneField(
        "Payment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="idempotency",
    )

    def __str__(self) -> str:
        return f"IdempotencyKey(key={self.key}, payment_id={self.payment_id if self.payment_id else None})"


class Payment(models.Model):
    PAYMENT_METHOD_PIX = "pix"
    PAYMENT_METHOD_CARD = "card"

    STATUS_CAPTURED = "captured"

    PAYMENT_METHOD_CHOICES = [
        (PAYMENT_METHOD_PIX, "PIX"),
        (PAYMENT_METHOD_CARD, "CARD"),
    ]

    PAYMENT_STATUS_CHOICES = [
        (STATUS_CAPTURED, "Captured"),
    ]

    payment_id = models.CharField(max_length=32, unique=True, editable=False)
    status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default=STATUS_CAPTURED)

    gross_amount = models.DecimalField(max_digits=20, decimal_places=2)
    platform_fee_amount = models.DecimalField(max_digits=20, decimal_places=2)
    net_amount = models.DecimalField(max_digits=20, decimal_places=2)

    payment_method = models.CharField(max_length=10, choices=PAYMENT_METHOD_CHOICES)
    installments = models.PositiveSmallIntegerField(null=True, blank=True)
    currency = models.CharField(max_length=3, default="BRL")

    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs) -> None:
        if not self.payment_id:
            self.payment_id = self._make_payment_id()
        super().save(*args, **kwargs)

    @staticmethod
    def _make_payment_id() -> str:
        return f"pmt_{uuid.uuid4().hex[:12]}"

    def __str__(self) -> str:
        return self.payment_id


class LedgerEntry(models.Model):
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="ledger_entries")
    sequence = models.PositiveIntegerField()

    recipient_id = models.CharField(max_length=64)
    role = models.CharField(max_length=32)

    amount = models.DecimalField(max_digits=20, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("payment", "sequence")]
        ordering = ["sequence"]

    def __str__(self) -> str:
        return f"LedgerEntry(payment={self.payment_id}, recipient={self.recipient_id}, amount={self.amount})"


class OutboxEvent(models.Model):
    TYPE_PAYMENT_CAPTURED = "payment_captured"

    STATUS_PENDING = "pending"
    STATUS_PUBLISHED = "published"

    type = models.CharField(max_length=64)
    status = models.CharField(max_length=20)
    payload = models.JSONField()

    created_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(null=True, blank=True)

    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="outbox_events")

    class Meta:
        indexes = [
            models.Index(fields=["type", "status"]),
        ]

    def __str__(self) -> str:
        return f"OutboxEvent(type={self.type}, status={self.status})"

