FROM python:3.11-slim

WORKDIR /app

# Install git for shallow cloning public HTTPS repositories
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src ./src
COPY docs ./docs

RUN pip install --no-cache-dir ".[web,polyglot]"

ENV GRAPHRAG_CLOUD_MODE=1
ENV GRAPHRAG_EMBEDDING_PROVIDER=hash
ENV PYTHONUNBUFFERED=1

EXPOSE 8010

# Run non-root in production
RUN useradd -m appuser && chown -R appuser:appuser /app
USER appuser

CMD ["sh", "-c", "exec python -m graphrag_analyzer.cli serve src --host 0.0.0.0 --port 8010 --provider \"${GRAPHRAG_EMBEDDING_PROVIDER:-hash}\""]
