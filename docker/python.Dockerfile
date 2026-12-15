# One image recipe for the copilot's Python services; PACKAGE and MODULE select the service.
# Build from the repository root. No data, model or key is ever copied in.
ARG PYTHON_IMAGE=python:3.12.16-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS builder
ARG PACKAGE
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_HTTP_TIMEOUT=300
WORKDIR /src
COPY pyproject.toml uv.lock README.md ./
COPY packages/ packages/
COPY apps/ apps/
COPY services/ services/
COPY eval/ eval/
RUN uv sync --locked --no-dev --no-editable --package "${PACKAGE}"

FROM ${PYTHON_IMAGE}
ARG MODULE
COPY --from=builder /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 HOST=0.0.0.0 MODULE=${MODULE}
RUN useradd --uid 10001 --create-home app \
    && install -d -o app /var/lib/copilot
USER app
CMD ["sh", "-c", "exec python -m \"$MODULE\""]
