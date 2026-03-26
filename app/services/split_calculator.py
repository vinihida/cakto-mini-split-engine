from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable


_TWO_PLACES = Decimal("0.01")


@dataclass(frozen=True)
class SplitInput:
    recipient_id: str
    role: str
    percent: int


@dataclass(frozen=True)
class Receivable:
    recipient_id: str
    role: str
    amount_cents: int

    def amount(self) -> Decimal:
        return _cents_to_decimal(self.amount_cents)


def _to_cents(amount: Decimal) -> int:
    q = amount.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    return int(q * 100)


def _cents_to_decimal(cents: int) -> Decimal:
    return (Decimal(cents) / Decimal(100)).quantize(_TWO_PLACES)


def _fee_bps(payment_method: str, installments: int | None) -> int:
    """
    Retorna fee em basis points (1bp = 0.01%).

    Regras:
      - PIX: 0%
      - CARD 1x: 3.99%
      - CARD 2..12: 4.99% + 2% por parcela extra
    """

    if payment_method == "pix":
        return 0

    if installments is None:
        installments = 1

    if installments == 1:
        return 399

    return 499 + (installments - 1) * 200


def calculate_platform_fee_cents(
    gross_amount: Decimal, payment_method: str, installments: int | None
) -> int:
    gross_cents = _to_cents(gross_amount)
    fee_bps = _fee_bps(payment_method, installments)

    numerator = gross_cents * fee_bps
    return (numerator + 5000) // 10000


def calculate_net_cents(
    gross_amount: Decimal, payment_method: str, installments: int | None
) -> tuple[int, int, int]:
    """
    Retorna (gross_cents, fee_cents, net_cents).
    """

    gross_cents = _to_cents(gross_amount)
    fee_cents = calculate_platform_fee_cents(gross_amount, payment_method, installments)
    net_cents = gross_cents - fee_cents
    return gross_cents, fee_cents, net_cents


def distribute_receivables_exact(
    net_cents: int, splits: Iterable[SplitInput]
) -> list[Receivable]:
    """
    Distribui exatamente `net_cents` entre os recebedores.

    Estratégia:
      1) calcula floor(net_cents * percent / 100) para cada recebedor em centavos
      2) calcula os remainders (o "resto" na divisão por 100)
      3) distribui os centavos restantes (sobra/falta) para os maiores remainders
    """

    items = []
    for i, s in enumerate(splits):
        numerator = net_cents * s.percent
        base = numerator // 100
        remainder = numerator % 100
        items.append(
            {
                "i": i,
                "recipient_id": s.recipient_id,
                "role": s.role,
                "amount_cents": base,
                "remainder": remainder,
            }
        )

    allocated = sum(x["amount_cents"] for x in items)
    remaining = net_cents - allocated

    items.sort(key=lambda x: (-x["remainder"], x["i"]))
    for k in range(remaining):
        items[k]["amount_cents"] += 1

    items.sort(key=lambda x: x["i"])

    return [
        Receivable(
            recipient_id=x["recipient_id"],
            role=x["role"],
            amount_cents=x["amount_cents"],
        )
        for x in items
    ]


def calculate_quote(
    *,
    amount: Decimal,
    currency: str,
    payment_method: str,
    installments: int | None,
    splits: list[SplitInput],
) -> dict:
    """
    Retorna os valores calculados (sem persistir).
    """

    if currency != "BRL":
        raise ValueError("currency_not_supported")

    gross_cents, fee_cents, net_cents = calculate_net_cents(amount, payment_method, installments)
    receivables = distribute_receivables_exact(net_cents, splits)

    return {
        "gross_amount": _cents_to_decimal(gross_cents),
        "platform_fee_amount": _cents_to_decimal(fee_cents),
        "net_amount": _cents_to_decimal(net_cents),
        "receivables": [
            {"recipient_id": r.recipient_id, "role": r.role, "amount": r.amount()} for r in receivables
        ],
    }

