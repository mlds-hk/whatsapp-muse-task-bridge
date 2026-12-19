FROM python:3.12-alpine

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    BRIDGE_BIND_HOST=127.0.0.1 \
    BRIDGE_BIND_PORT=8787 \
    DB_PATH=/data/bridge.db

WORKDIR /app
COPY src ./src
COPY wrapper.py ./wrapper.py

RUN addgroup -S bridge && adduser -S bridge -G bridge \
    && mkdir -p /data && chown bridge:bridge /data

USER bridge
VOLUME ["/data"]
EXPOSE 8787

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/healthz', timeout=4)"

# Wrapper runs /data/app/current when a self-update is installed,
# otherwise the image-bundled code; see docs/self-update.md.
CMD ["python", "wrapper.py"]
