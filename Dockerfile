FROM node:24-bookworm-slim AS ui
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/ ./
RUN npm run type-check && npm run build:h5

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 \
    UPLOAD_DIR=/data/uploads DIST_DIR=/app/dist PORT=8080
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY bridge/*.py ./bridge/
COPY bridge/profile ./bridge/profile/
COPY scripts ./scripts
COPY schema-v*.sql ./
COPY --from=ui /build/dist/build/h5 ./dist
RUN chmod +x ./scripts/docker-entrypoint.sh
EXPOSE 8080
ENTRYPOINT ["./scripts/docker-entrypoint.sh"]
CMD ["gunicorn", "--workers", "2", "--threads", "4", "--timeout", "180", "--bind", "0.0.0.0:8080", "backend.app:app"]
