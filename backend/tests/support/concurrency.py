"""Lanza N llamadas a la vez: hilos, una barrera de arranque y un cliente HTTP por hilo."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any, TypeVar

import httpx

T = TypeVar("T")


def run_concurrently(
    base_url: str,
    n: int,
    call: Callable[[httpx.Client, int], T],
    *,
    timeout: float = 60.0,
) -> list[T | BaseException]:
    barrier = threading.Barrier(n)
    results: list[Any] = [None] * n

    def worker(i: int) -> None:
        with httpx.Client(base_url=base_url, timeout=timeout) as client:
            try:
                barrier.wait(timeout=timeout)
                results[i] = call(client, i)
            except BaseException as exc:  # noqa: BLE001 - se devuelve para verificarlo
                results[i] = exc

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout + 30)
    return results


def run_functions(fns: list[Callable[[], T]], timeout: float = 60.0) -> list[T | BaseException]:
    """Ejecuta funciones (sin HTTP) a la vez, con una barrera de arranque."""
    barrier = threading.Barrier(len(fns))
    results: list[Any] = [None] * len(fns)

    def worker(i: int) -> None:
        try:
            barrier.wait(timeout=timeout)
            results[i] = fns[i]()
        except BaseException as exc:  # noqa: BLE001
            results[i] = exc

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(len(fns))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout + 30)
    return results
