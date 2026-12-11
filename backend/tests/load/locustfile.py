"""Prueba de carga a escala reducida (research R20, T123).

- Perfil A (sala): miles de aficionados ingresan en pocos segundos y consultan su turno
  respetando Retry-After. Se recomienda bajar la capacidad de la sala a 100.
- Perfil B (compra): los admitidos apartan 1 o 2 asientos (30 % de los pedidos van a un grupo
  chico de asientos "calientes" para generar contención) y compran con tok_approve, tok_decline o
  tok_flaky.

Uso:  docker compose --profile load up locust   (interfaz en http://localhost:8089)
      Usuarios sugeridos: 20 000, tasa de llegada ~350/s (60 s).
"""

from __future__ import annotations

import random
import sys
import uuid
from pathlib import Path

from locust import HttpUser, between, events, task

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from _demo import SEED_MATCH_ID, token  # noqa: E402

HOT_ROWS = ["A"]
ZONES = {"Tribuna": 40, "Preferencia": 56, "General": 64}
HOT_SHARE = 0.30
PAYMENT_TOKENS = ["tok_approve", "tok_approve", "tok_decline", "tok_flaky"]


def _row_label(i: int) -> str:
    return chr(65 + i) if i < 26 else chr(64 + i // 26) + chr(65 + i % 26)


@events.init_command_line_parser.add_listener
def _(parser) -> None:  # type: ignore[no-untyped-def]
    parser.add_argument("--match-id", default=SEED_MATCH_ID)


class Fan(HttpUser):
    wait_time = between(0.5, 1.5)

    def on_start(self) -> None:
        self.sub = f"load-{uuid.uuid4().hex[:12]}"
        self.headers = {"Authorization": f"Bearer {token(self.sub)}"}
        self.match = self.environment.parsed_options.match_id
        self.turn_url: str | None = None
        self.done = False
        self.next_poll = 0.0

    def _post(self, path: str, body: dict, name: str):  # type: ignore[no-untyped-def,type-arg]
        headers = {**self.headers, "Idempotency-Key": str(uuid.uuid4())}
        return self.client.post(path, json=body, headers=headers, name=name, catch_response=True)

    @task
    def flow(self) -> None:
        if self.done:
            return
        if self.turn_url is None:
            with self._post(f"/v1/matches/{self.match}/turns", {}, "POST turns") as resp:
                if resp.status_code in (200, 201):
                    self.turn_url = resp.headers["Location"]
                    resp.success()
                elif resp.status_code == 409:
                    self.done = True
                    resp.success()
            return
        with self.client.get(
            self.turn_url, headers=self.headers, name="GET turn", catch_response=True
        ) as resp:
            if resp.status_code != 200:
                return
            state = resp.json()["state"]
            resp.success()
        if state == "WAITING":
            # Respeta Retry-After (perfil A).
            self.wait_time = lambda: float(resp.headers.get("Retry-After", "3"))  # type: ignore[method-assign]
            return
        if state == "ENDED":
            self.done = True
            return
        self._buy()

    def _buy(self) -> None:
        if random.random() < HOT_SHARE:  # noqa: S311 - carga
            zone, row = "Tribuna", random.choice(HOT_ROWS)  # noqa: S311
            numbers = [random.randint(1, 20)]  # noqa: S311
        else:
            zone = random.choice(list(ZONES))  # noqa: S311
            row = _row_label(random.randrange(ZONES[zone]))  # noqa: S311
            first = random.randint(1, 249)  # noqa: S311
            numbers = [first, first + 1][: random.randint(1, 2)]  # noqa: S311
        seats = [{"zone": zone, "row": row, "number": n} for n in numbers]
        with self._post(
            f"/v1/matches/{self.match}/reservations", {"seats": seats}, "POST reservations"
        ) as resp:
            if resp.status_code in (403, 409):
                resp.success()  # contención esperada
                if resp.status_code == 403:
                    self.done = True
                return
            if resp.status_code != 201:
                return
            rid = resp.json()["reservation_id"]
        with self._post(
            f"/v1/reservations/{rid}/purchases",
            {"payment_token": random.choice(PAYMENT_TOKENS)},  # noqa: S311
            "POST purchases",
        ) as resp:
            if resp.status_code == 202:
                resp.success()
        self.done = True
