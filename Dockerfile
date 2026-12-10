FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /service

# SKA_OFFLINE_BUILD=1 installs from docker/wheels/ (bind-mounted at build time, optional).
ARG SKA_OFFLINE_BUILD=0
# docker/ always exists (tracked README); docker/wheels/ is optional and gitignored.
COPY requirements.txt .
COPY docker /tmp/docker
RUN if [ "$SKA_OFFLINE_BUILD" = "1" ]; then \
        pip install --no-index --find-links=/tmp/docker/wheels -r requirements.txt; \
    else \
        pip install --no-cache-dir -r requirements.txt; \
    fi \
    && rm -rf /tmp/docker

RUN useradd --system --uid 10001 --home-dir /service skaapp \
    && mkdir -p /service/var \
    && chown skaapp /service/var

COPY app ./app
COPY scripts ./scripts
COPY demo_docs ./demo_docs

USER skaapp
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --retries=30 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"
CMD ["python", "-m", "uvicorn", "app.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
