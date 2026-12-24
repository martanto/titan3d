# Optional container image: builds the frontend, then runs the API + UI with uv.
# Build from the repository root:  docker build -f deploy/Dockerfile -t titan3d .
# APP_ENV=production below makes every request need a token or password (see deploy/README.md).
FROM node:22-slim AS web
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci
COPY frontend/ ./
COPY backend/openapi.json /src/backend/openapi.json
RUN npm run build

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
ARG GIT_COMMIT=unknown
ENV UV_COMPILE_BYTECODE=1 \
    UV_NO_CACHE=1 \
    UV_LINK_MODE=copy \
    TITAN3D_GIT_COMMIT=${GIT_COMMIT} \
    APP_ENV=production \
    APP_DEBUG=False \
    TITAN3D_OUTPUT_DIR=/app/output \
    TITAN3D_FRONTEND_DIST=/app/frontend/dist \
    NUMBA_CACHE_DIR=/app/output/numba-cache \
    PATH=/app/backend/.venv/bin:$PATH
# rasterio needs libexpat, which the slim image lacks
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock backend/.python-version backend/README.md backend/LICENSE* ./
RUN uv sync --locked --no-dev --no-install-project
COPY backend/src ./src
RUN uv sync --locked --no-dev
COPY --from=web /src/frontend/dist /app/frontend/dist
RUN useradd --create-home titan && mkdir -p /app/output && chown titan /app/output
USER titan
EXPOSE 8000
CMD ["titan3d", "serve", "--host", "0.0.0.0", "--port", "8000"]
