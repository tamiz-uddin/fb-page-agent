FROM node:lts-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATABASE_PATH=/data/agent.db \
    KNOWLEDGE_FILE=/data/knowledge.md \
    STATIC_DIR=/app/web/dist \
    COOKIE_SECURE=true
WORKDIR /app/fb_agent
COPY fb_agent/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY fb_agent/*.py fb_agent/knowledge.md fb_agent/pretraining.md fb_agent/alembic.ini ./
COPY fb_agent/migrations ./migrations
COPY fb_agent/connectors ./connectors
COPY --from=web /web/dist /app/web/dist
RUN useradd --system --uid 10001 agent && mkdir -p /data && chown agent /data
USER agent
VOLUME ["/data"]
EXPOSE 8000
# One worker only: the live stream and login throttling live in process memory.
CMD ["sh", "-c", "kdir=$(dirname \"$KNOWLEDGE_FILE\"); [ -f \"$KNOWLEDGE_FILE\" ] || cp knowledge.md \"$KNOWLEDGE_FILE\"; [ -f \"$kdir/pretraining.md\" ] || cp pretraining.md \"$kdir/\"; exec uvicorn app:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips='*' --no-server-header"]
