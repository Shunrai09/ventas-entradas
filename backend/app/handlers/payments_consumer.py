"""Lambda del consumidor de pagos: handler SQS delgado con ReportBatchItemFailures."""

from __future__ import annotations

from typing import Any

from app.observability import correlation_scope, logger, tracer
from app.services import payments


@tracer.capture_lambda_handler
def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    if context is not None and hasattr(context, "aws_request_id"):
        logger.append_keys(function_request_id=context.aws_request_id)
    failures: list[dict[str, str]] = []
    for record in event.get("Records", []):
        attrs = record.get("messageAttributes") or {}
        cid = (attrs.get("correlation_id") or {}).get("stringValue")
        with correlation_scope(cid):
            try:
                outcome = payments.process(record.get("body", ""))
                logger.info("Mensaje procesado", extra={"outcome": outcome})
            except payments.InvalidMessage:
                logger.error("Mensaje inválido", extra={"message_id": record.get("messageId")})
                failures.append({"itemIdentifier": record.get("messageId", "")})
            except Exception:
                logger.exception(
                    "Falló el procesamiento del mensaje",
                    extra={"message_id": record.get("messageId")},
                )
                failures.append({"itemIdentifier": record.get("messageId", "")})
    return {"batchItemFailures": failures}
