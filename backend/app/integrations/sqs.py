"""Cliente de SQS (ElasticMQ en local, SQS en AWS) con el endpoint configurable."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

import boto3
from botocore.config import Config

from app.config import get_settings

if TYPE_CHECKING:
    from mypy_boto3_sqs import SQSClient

_client: SQSClient | None = None
_lock = threading.Lock()

MAX_BATCH = 10


def get_client() -> SQSClient:
    global _client
    if _client is None:
        with _lock:
            if _client is None:
                settings = get_settings()
                _client = boto3.client(
                    "sqs",
                    region_name=settings.aws_region,
                    endpoint_url=settings.sqs_endpoint_url or None,
                    # Los reintentos los maneja services/retry.py (1, 2 y 4 s).
                    config=Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 1}),
                )
    return _client


def reset_client() -> None:
    global _client
    with _lock:
        _client = None


def send_batch(queue_url: str, messages: list[dict[str, Any]]) -> list[str]:
    """Envía hasta 10 mensajes. Cada uno trae id, body, event_type y correlation_id.

    Devuelve los id que SQS aceptó; los rechazados se vuelven a reclamar más adelante.
    """
    if not messages:
        return []
    if len(messages) > MAX_BATCH:
        raise ValueError("SendMessageBatch admite hasta 10 mensajes")
    response = get_client().send_message_batch(
        QueueUrl=queue_url,
        Entries=[
            {
                "Id": m["id"],
                "MessageBody": m["body"],
                "MessageAttributes": {
                    "event_type": {"DataType": "String", "StringValue": m["event_type"]},
                    "correlation_id": {"DataType": "String", "StringValue": m["correlation_id"]},
                },
            }
            for m in messages
        ],
    )
    return [entry["Id"] for entry in response.get("Successful", [])]
