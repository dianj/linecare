# --- Stage 1: the models ------------------------------------------------------------------------------------------
# Downloaded at build time, so the container starts offline: the ONNX embedder for the knowledge base and the Whisper
# model for voice input. A stage of its own that does not depend on requirements.txt, so a dependency change does
# not download the models again. WHISPER_AT_BUILD=none skips Whisper (1.6 GB; CI checks only the API): voice input
# then downloads it on the first voice request.
# The base image by digest (multi-arch index): a rebuild gets the same OS packages; Dependabot proposes updates.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS models
ARG WHISPER_AT_BUILD=large-v3-turbo
ENV PIP_NO_CACHE_DIR=1 HF_HOME=/models/hf
RUN pip install "fastembed>=0.9.1,<1" "faster-whisper>=1.2.1,<2" "av<19"
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', cache_dir='/models/fastembed')"
RUN if [ "$WHISPER_AT_BUILD" != "none" ]; then \
        python -c "from faster_whisper.utils import download_model; download_model('$WHISPER_AT_BUILD')"; \
    else mkdir -p /models/hf; fi

# --- Stage 2: the app ---------------------------------------------------------------------------------------------
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Security fixes released after the pinned base image (the CI Trivy scan fails on any fixable HIGH/CRITICAL).
# CI passes the date here, so this cached layer is rebuilt at least once a day and picks up new Debian fixes.
ARG APT_REFRESH=none
RUN echo "apt refresh: $APT_REFRESH" && apt-get update && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# Exact versions from the lock, every file checked against its hash (SECURITY.md).
COPY requirements.lock .
RUN pip install --require-hashes -r requirements.lock

# Run as an unprivileged user; data/ (SQLite, the Chroma index) is the only writable place and a volume, so the models
# live outside it. The container runs in UTC; business time comes from BUSINESS_TIMEZONE (mocks/clock.py).
RUN useradd --create-home --uid 1000 app
ENV EMBED_CACHE_DIR=/app/models/fastembed \
    HF_HOME=/app/models/hf \
    BUSINESS_TIMEZONE=Europe/Sofia
COPY --from=models --chown=app:app /models /app/models
COPY --chown=app:app . .
RUN mkdir -p /app/data && chown app:app /app/data
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000"]
