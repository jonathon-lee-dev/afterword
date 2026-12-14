# Afterword's processing server (docs/server-design.md, server/README.md).
#
# Build from the repository's root folder:
#     docker build -f server/Dockerfile -t afterword-server .
#
# The models are not in the image: mount them at /app/models (filled by scripts/setup_models.py).
# The server checks them against scripts/model_hashes.json when it starts, and refuses to start if
# they differ from the ones the laptops use. Jobs and the device list live in /data; the HTTPS
# certificate and key go in /certs.

FROM python:3.12-slim-bookworm

ENV PYTHONUTF8=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    HF_HUB_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    PYANNOTE_METRICS_ENABLED=0

# libsndfile reads and writes the FLAC recordings (soundfile).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "uv>=0.13.10"

WORKDIR /app

# The libraries first, from the same uv.lock the laptops install from, so the server runs exactly the
# versions they run. The window's libraries (Qt) and the Windows sound library are left out.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --group server --no-install-project \
        --no-install-package pyside6 \
        --no-install-package pyside6-addons \
        --no-install-package pyside6-essentials \
        --no-install-package pyside6-pdf \
        --no-install-package pyside6-webengine \
        --no-install-package shiboken6 \
        --no-install-package pyaudiowpatch \
    && rm -rf /root/.cache

COPY app ./app
COPY server ./server
COPY scripts/setup_models.py scripts/model_hashes.json ./scripts/

RUN useradd --system --uid 10001 --home-dir /nonexistent afterword \
    && mkdir -p /data /app/models /certs \
    && chown afterword /data

USER afterword
# ORT_DISABLE_TELEMETRY: ONNX Runtime's Linux build otherwise sends usage events to Microsoft from its
# native code, in the server and in every pipeline it starts (app/pipeline/__init__.py sets it too).
# Here, after the libraries, so changing it does not download them again.
ENV PATH="/app/.venv/bin:${PATH}" \
    AFTERWORD_SERVER_DATA=/data \
    ORT_DISABLE_TELEMETRY=1
VOLUME ["/data"]
EXPOSE 8443

HEALTHCHECK --interval=60s --timeout=10s --start-period=30s \
    CMD python -c "import ssl, urllib.request; urllib.request.urlopen('https://127.0.0.1:8443/healthz', context=ssl._create_unverified_context(), timeout=5)" || exit 1

ENTRYPOINT ["python", "-m", "server"]
CMD ["serve", "--certificate", "/certs/cert.pem", "--key", "/certs/key.pem"]
