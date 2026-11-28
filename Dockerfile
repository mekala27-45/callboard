# One image. Node builds the interface, Python runs the service, the worker and the simulator.

FROM node:22-slim AS interface
WORKDIR /ui
RUN corepack enable
COPY ui/package.json ui/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY ui/ ./
RUN pnpm build

FROM python:3.13-slim AS service
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY callboard/ callboard/
COPY docs/runbooks/ docs/runbooks/
COPY --from=interface /ui/dist callboard/web/static
RUN uv sync --frozen --no-dev

# Three threaded processes share 512 MB. Two malloc arenas each, not one per thread.
ARG GIT_COMMIT=unknown
ENV CALLBOARD_COMMIT=$GIT_COMMIT \
    MALLOC_ARENA_MAX=2 \
    PATH="/app/.venv/bin:$PATH"

RUN useradd --system --uid 10001 callboard
USER callboard
EXPOSE 8000
CMD ["python", "-m", "callboard.supervisor"]
