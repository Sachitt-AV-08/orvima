FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir ".[mcp,cache]" && \
    playwright install --with-deps chromium

EXPOSE 8301

CMD ["orvima", "serve", "--host", "0.0.0.0", "--port", "8301"]
