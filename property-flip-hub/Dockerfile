FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SOURCED_DATA_DIR=/data

WORKDIR /app

# Runtime data lives on a Coolify volume mounted at /data.
RUN groupadd --system --gid 10001 sourced \
 && useradd --system --uid 10001 --gid sourced --create-home sourced \
 && mkdir -p /data \
 && chown -R sourced:sourced /data

COPY --chown=sourced:sourced . .

USER sourced

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"

# The container listens on all interfaces; Coolify's proxy terminates TLS.
CMD ["python3", "server.py", "--host", "0.0.0.0", "--port", "8000"]
