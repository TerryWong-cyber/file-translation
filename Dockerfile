ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FILE_TRANSLATION_HOST=0.0.0.0 \
    FILE_TRANSLATION_PORT=8035

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-cjk libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install --no-cache-dir '.[documents]' \
    && python -m pip check \
    && useradd --create-home --uid 10001 app

USER app
EXPOSE 8035
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['FILE_TRANSLATION_PORT'] + '/health/live', timeout=3).close()"]
CMD ["file-translation"]
