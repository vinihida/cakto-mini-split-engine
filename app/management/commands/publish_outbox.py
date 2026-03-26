"""
Simula o passo de producao em que um worker le a tabela outbox e publica na fila.

Aqui nao ha RabbitMQ/SQS: apenas marca `pending` -> `published` de forma atomica
(compare-and-set no status), o que e o ganho apos "enqueue" bem-sucedido.
Em producao, neste mesmo ponto voce chamaria o client da fila com o payload.
"""

from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.utils import timezone

from app.models import OutboxEvent


class Command(BaseCommand):
    help = "Processa eventos outbox pendentes (simula publicacao em fila)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=500,
            help="Maximo de linhas a considerar por execucao (default 500).",
        )

    def handle(self, *args, **options):
        limit = max(1, options["limit"])
        now = timezone.now()
        published = 0

        use_row_lock = connection.vendor == "postgresql"

        while published < limit:
            batch_cap = min(50, limit - published)
            if use_row_lock:
                with transaction.atomic():
                    ev = (
                        OutboxEvent.objects.select_for_update(skip_locked=True)
                        .filter(
                            status=OutboxEvent.STATUS_PENDING,
                            type=OutboxEvent.TYPE_PAYMENT_CAPTURED,
                        )
                        .order_by("pk")
                        .first()
                    )
                    if not ev:
                        break
                    ev.status = OutboxEvent.STATUS_PUBLISHED
                    ev.published_at = now
                    ev.save(update_fields=["status", "published_at"])
                published += 1
                self.stdout.write(
                    f"outbox id={ev.pk} payment_id={ev.payload.get('payment_id')} -> "
                    f"published (simular enqueue payment_captured)"
                )
                continue

            pending = list(
                OutboxEvent.objects.filter(
                    status=OutboxEvent.STATUS_PENDING,
                    type=OutboxEvent.TYPE_PAYMENT_CAPTURED,
                ).order_by("pk")[:batch_cap]
            )
            if not pending:
                break

            for ev in pending:
                updated = OutboxEvent.objects.filter(
                    pk=ev.pk,
                    status=OutboxEvent.STATUS_PENDING,
                ).update(
                    status=OutboxEvent.STATUS_PUBLISHED,
                    published_at=now,
                )
                if updated:
                    published += 1
                    self.stdout.write(
                        f"outbox id={ev.pk} payment_id={ev.payload.get('payment_id')} -> "
                        f"published (simular enqueue payment_captured)"
                    )

        if published == 0:
            self.stdout.write("Nenhum evento pending.")
        else:
            self.stdout.write(self.style.SUCCESS(f"Total publicado nesta execucao: {published}"))
