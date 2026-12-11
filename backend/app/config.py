"""Configuración del backend (plan.md, sección Configuración).

Todo sale de variables de entorno, en un solo lugar. La capacidad y la vigencia del acceso son solo
los valores por defecto de una sala nueva: una sala existente se ajusta en waiting_rooms
(Principio IX). La duración de la reserva (300 s) no es configurable: es una constante de
services/reservations.py (Principio II).
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", frozen=True)

    # --- Entorno ---------------------------------------------------------------------------------
    # local, demo o prod. Los scripts destructivos (expire_now, seed en AWS) se niegan en prod.
    app_env: str = "local"

    # --- Base de datos ---------------------------------------------------------------------------
    database_url: str | None = None
    # En AWS: secreto de Secrets Manager con host, port, username, password y dbname.
    db_secret_arn: str | None = None
    db_host: str | None = None
    db_name: str = "ventas"
    db_sslmode: str | None = None
    db_pool_min_size: int = 1
    db_pool_max_size: int = 2
    db_connect_timeout_seconds: int = 3
    # Espera máxima por una conexión libre del pool: si se agota, 503 (FR-026).
    db_pool_timeout_seconds: float = 3.0
    # research R17: 2 s en la API, 10 s en los procesos; 500 ms de espera por bloqueos.
    api_statement_timeout_ms: int = 2000
    worker_statement_timeout_ms: int = 10000
    lock_timeout_ms: int = 500

    # --- Sala de espera --------------------------------------------------------------------------
    waiting_room_default_capacity: int = 1000
    waiting_room_access_ttl_seconds: int = 120
    poll_near_seconds: int = 3
    poll_mid_seconds: int = 15
    poll_far_seconds: int = 60
    poll_near_position: int = 1000
    poll_mid_position: int = 10000

    # --- Ticker ----------------------------------------------------------------------------------
    tick_interval_seconds: float = 1.0
    # El handler de Lambda deja de iniciar ciclos cuando quedan menos de estos milisegundos.
    tick_lambda_margin_ms: int = 15000
    idempotency_cleanup_every_seconds: float = 60.0

    # --- SQS -------------------------------------------------------------------------------------
    sqs_endpoint_url: str | None = None
    payments_queue_url: str = ""
    aws_region: str = "us-east-1"
    # Solo el poller local: visibilidad de un mensaje fallido, para ver la reentrega en la demo.
    local_retry_visibility_seconds: int = 10

    # --- JWT -------------------------------------------------------------------------------------
    jwt_issuer: str = "ventas-entradas-local"
    jwt_audience: str = "ventas-entradas-api"
    jwt_public_key: str | None = None
    jwt_public_key_file: str | None = None
    jwt_jwks_url: str | None = None

    # --- Pasarela simulada -----------------------------------------------------------------------
    gateway_slow_delay_seconds: float = 5.0

    # --- API -------------------------------------------------------------------------------------
    cors_allowed_origins: str = ""
    # Ruta de prueba que fuerza un 500 (solo la registran las pruebas).
    metrics_enabled: bool = True

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
