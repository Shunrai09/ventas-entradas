"""Consumidor local de la cola payments (research R25).

Hace sondeo largo sobre ElasticMQ, arma un evento con forma de SQS, invoca el mismo handler que en
Lambda (app.handlers.payments_consumer.handler), borra los mensajes procesados y deja visibles los
fallidos: SQS los reentrega y, tras 3 recepciones, van a la DLQ.
"""

from __future__ import annotations

import signal
import sys
import threading
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.handlers.payments_consumer import handler  # noqa: E402
from app.integrations.sqs import get_client  # noqa: E402
from app.observability import logger  # noqa: E402

_stop = threading.Event()


def to_lambda_event(messages: list[dict[str, Any]]) -> dict[str, Any]:
    records = []
    for m in messages:
        attrs = {
            name: {"stringValue": value.get("StringValue"), "dataType": value.get("DataType")}
            for name, value in (m.get("MessageAttributes") or {}).items()
        }
        records.append(
            {
                "messageId": m["MessageId"],
                "receiptHandle": m["ReceiptHandle"],
                "body": m["Body"],
                "messageAttributes": attrs,
                "attributes": m.get("Attributes", {}),
                "eventSource": "aws:sqs",
            }
        )
    return {"Records": records}


def poll_once(queue_url: str, wait_seconds: int = 4, retry_visibility: int = 10) -> int:
    """Un sondeo largo. wait_seconds queda por debajo del read_timeout de 5 s del cliente."""
    client = get_client()
    response = client.receive_message(
        QueueUrl=queue_url,
        MaxNumberOfMessages=1,
        WaitTimeSeconds=wait_seconds,
        MessageAttributeNames=["All"],
        AttributeNames=["ApproximateReceiveCount"],
    )
    messages: list[dict[str, Any]] = list(response.get("Messages", []))  # type: ignore[arg-type]
    if not messages:
        return 0
    result = handler(to_lambda_event(messages), None)
    failed = {f["itemIdentifier"] for f in result["batchItemFailures"]}
    for m in messages:
        if m["MessageId"] in failed:
            client.change_message_visibility(
                QueueUrl=queue_url,
                ReceiptHandle=m["ReceiptHandle"],
                VisibilityTimeout=retry_visibility,
            )
        else:
            client.delete_message(QueueUrl=queue_url, ReceiptHandle=m["ReceiptHandle"])
    return len(messages)


def main() -> None:
    settings = get_settings()

    def _handle(signum: int, _frame: Any) -> None:
        _stop.set()

    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    logger.info("Consumidor local de pagos iniciado")
    while not _stop.is_set():
        try:
            poll_once(
                settings.payments_queue_url,
                retry_visibility=settings.local_retry_visibility_seconds,
            )
        except Exception:
            logger.exception("Falló el sondeo de SQS; se reintenta")
            _stop.wait(2)


if __name__ == "__main__":
    main()
