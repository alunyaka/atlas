FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends git openssh-client ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 10001 atlas && useradd --create-home -u 10001 -g atlas atlas \
    && install -d -m 0700 -o atlas -g atlas /data
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=proxy_ca \
    if [ -f /run/secrets/proxy_ca ]; then export PIP_CERT=/run/secrets/proxy_ca; fi; \
    pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY --chown=10001:10001 tools/ tools/
COPY --chown=10001:10001 web/ web/
COPY --chown=10001:10001 examples/ examples/
USER 10001:10001
ENV ATLAS_HOME=/data HOME=/home/atlas PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3000/healthz', timeout=3).close()"]
CMD ["gunicorn", "--workers", "1", "--threads", "8", "--timeout", "120", "--bind", "0.0.0.0:3000", "tools.company:create_app()"]
