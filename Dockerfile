FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/index.html frontend/tsconfig.json frontend/*.config.* ./
COPY frontend/public ./public
COPY frontend/src ./src
RUN npm run build

FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.source="https://github.com/angrycat67/incident-rag-assistant"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 RAG_MODE=demo
WORKDIR /opt/atlas/backend
COPY backend/requirements-demo.txt ./
RUN pip install --no-cache-dir -r requirements-demo.txt
COPY backend/app ./app
COPY backend/data/service_map.json ./data/service_map.json
COPY backend/data/synthetic_corpus ./data/synthetic_corpus
COPY --from=frontend /build/dist /opt/atlas/frontend/dist
USER 65532:65532
EXPOSE 8010
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/api/health', timeout=3).close()"
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
