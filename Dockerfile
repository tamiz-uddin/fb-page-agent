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
    COOKIE_SECURE=true \
    AGENT_TIMEZONE=Asia/Dhaka
WORKDIR /app/fb_agent
COPY fb_agent/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY fb_agent/*.py fb_agent/knowledge.md fb_agent/pretraining.md fb_agent/alembic.ini ./
COPY fb_agent/migrations ./migrations
COPY fb_agent/connectors ./connectors
COPY fb_agent/evals ./evals
COPY --from=web /web/dist /app/web/dist
RUN useradd --system --uid 10001 agent && mkdir -p /data && chown agent /data
USER agent
VOLUME ["/data"]
EXPOSE 8000
# One worker only: the live stream and login throttling live in process memory.
# --forwarded-allow-ips must never be '*': that trusts X-Forwarded-For from
# anyone, so an attacker could rotate a spoofed first entry and the login
# lockout (keyed on the client IP) would never trip. Only loopback/private
# addresses may be the proxy: in Compose the app port is published on
# 127.0.0.1 only and the proxy (host Nginx via the Docker bridge, or the
# Caddy container) reaches it from a private address. Uvicorn then walks
# X-Forwarded-For from the right to the first untrusted address, so a
# spoofed entry a proxy merely appended to is ignored. Narrow this further
# with FORWARDED_ALLOW_IPS in fb_agent/.env (e.g. your Docker network CIDR);
# a value containing '*' is refused and the safe default is used instead.
CMD ["sh", "-c", "kdir=$(dirname \"$KNOWLEDGE_FILE\"); [ -f \"$KNOWLEDGE_FILE\" ] || cp knowledge.md \"$KNOWLEDGE_FILE\"; [ -f \"$kdir/pretraining.md\" ] || cp pretraining.md \"$kdir/\"; case \"${FORWARDED_ALLOW_IPS:-}\" in *'*'*) echo 'FORWARDED_ALLOW_IPS must not contain *; using loopback/private proxy ranges' >&2; FORWARDED_ALLOW_IPS='';; esac; exec uvicorn app:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16}\" --no-server-header"]
