"""Reintentos con esperas de 1, 2 y 4 s, solo para errores transitorios (T040)."""

from __future__ import annotations

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from app.services.retry import TransientError, is_transient, run_with_retries


def _failing(times: int, exc: Exception):  # type: ignore[no-untyped-def]
    calls = {"n": 0}

    def op() -> str:
        calls["n"] += 1
        if calls["n"] <= times:
            raise exc
        return "ok"

    return op, calls


def test_waits_1_2_4_and_succeeds() -> None:
    waits: list[float] = []
    op, calls = _failing(3, TimeoutError("timeout"))
    assert run_with_retries(op, dependency="x", sleep=waits.append) == "ok"
    assert waits == [1.0, 2.0, 4.0]
    assert calls["n"] == 4


def test_stops_after_three_retries() -> None:
    waits: list[float] = []
    op, calls = _failing(10, TransientError("503"))
    with pytest.raises(TransientError):
        run_with_retries(op, dependency="x", sleep=waits.append)
    assert waits == [1.0, 2.0, 4.0]
    assert calls["n"] == 4


def test_non_transient_is_not_retried() -> None:
    waits: list[float] = []
    op, calls = _failing(1, ValueError("negocio"))
    with pytest.raises(ValueError):
        run_with_retries(op, dependency="x", sleep=waits.append)
    assert waits == []
    assert calls["n"] == 1


def _client_error(status: int, code: str) -> ClientError:
    return ClientError(
        {"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status}}, "SendMessage"
    )


@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError(),
        ConnectionError(),
        TransientError(),
        EndpointConnectionError(endpoint_url="http://sqs"),
        _client_error(500, "InternalError"),
        _client_error(400, "ThrottlingException"),
    ],
)
def test_transient_errors(exc: BaseException) -> None:
    assert is_transient(exc)


@pytest.mark.parametrize("exc", [ValueError(), _client_error(400, "InvalidParameterValue")])
def test_non_transient_errors(exc: BaseException) -> None:
    assert not is_transient(exc)


def test_on_retry_is_called_per_retry() -> None:
    seen: list[int] = []
    op, _ = _failing(2, TimeoutError())
    run_with_retries(
        op, dependency="x", sleep=lambda _: None, on_retry=lambda a, _e: seen.append(a)
    )
    assert seen == [1, 2]
