# syntax=docker/dockerfile:1

# Imagen del backend para docker compose.
#   runtime: la comparten la API, el ticker y el consumidor de pagos. Sin herramientas de desarrollo
#            y con un usuario sin privilegios.
#   dev:     agrega pytest, ruff, mypy, pip-audit y cfn-lint para correr las pruebas y la puerta de
#            calidad en Linux. El servicio tests de compose monta ./backend encima del código.
#   load:    runtime más el grupo load (Locust) para la prueba de carga a escala reducida.
# En AWS, las Lambdas se empaquetan con SAM, no con esta imagen.

# La misma versión de uv que generó uv.lock.
FROM ghcr.io/astral-sh/uv:0.13.14 AS uv

FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:${PATH}"
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app

# Dependencias de ejecución y uvicorn (grupo server), resueltas desde uv.lock sin cambiarlo.
FROM base AS runtime-deps
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --group server --no-install-project

FROM base AS runtime
COPY --from=runtime-deps /opt/venv /opt/venv
COPY app/ ./app/
COPY scripts/ ./scripts/
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# Todo lo de runtime más el grupo dev. Las cachés de las herramientas van a /tmp para no escribir
# en el directorio montado.
FROM base AS dev
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --group server --no-install-project
COPY . .
ENV RUFF_CACHE_DIR=/tmp/ruff-cache \
    MYPY_CACHE_DIR=/tmp/mypy-cache \
    PYTEST_ADDOPTS="-p no:cacheprovider"
USER app
CMD ["pytest"]

# Runtime más Locust (grupo load) para el servicio locust del perfil load de compose.
FROM base AS load
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --group server --group load --no-install-project
COPY app/ ./app/
COPY scripts/ ./scripts/
COPY tests/load/ ./tests/load/
USER app
EXPOSE 8089
CMD ["locust", "-f", "tests/load/locustfile.py"]
