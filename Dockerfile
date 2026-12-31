# syntax=docker/dockerfile:1

# ---------- 阶段 1：构建前端（Vue 3 + Vite） ----------
FROM node:22-alpine AS frontend

ARG NPM_REGISTRY=https://registry.npmjs.org

WORKDIR /web

COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -n "$NPM_REGISTRY" ]; then npm config set registry "$NPM_REGISTRY"; fi \
    && (npm ci --no-audit --no-fund || npm install --no-audit --no-fund)

COPY frontend/ ./
RUN npm run build


# ---------- 阶段 2：运行镜像（后端 + 已构建前端静态资源） ----------
FROM python:3.12-slim

ARG PIP_INDEX_URL=https://pypi.org/simple

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MOCORE_DATA_DIR=/data \
    MOCORE_PORT=8787 \
    MOCORE_FRONTEND_DIR=/app/frontend/dist

WORKDIR /app

# 时区数据（slim 镜像默认不带 tzdata，缺了它 compose 里的 TZ 不会生效，时间会显示成 UTC）
ENV TZ=Asia/Shanghai
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY backend/pyproject.toml /app/backend/pyproject.toml
COPY backend/app /app/backend/app
RUN if [ -n "$PIP_INDEX_URL" ]; then pip install --index-url "$PIP_INDEX_URL" /app/backend; else pip install /app/backend; fi

COPY --from=frontend /web/dist /app/frontend/dist

EXPOSE 8787

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8787/api/health', timeout=3).status == 200 else 1)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8787"]
