FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/app/.cache/huggingface
WORKDIR /app

# REQUIREMENTS=requirements-runtime.txt (default) installs the knowledge base, agents and
# live scoring; CPU-only PyTorch keeps sentence-transformers from pulling CUDA wheels.
ARG REQUIREMENTS=requirements-runtime.txt
COPY requirements*.txt ./
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r ${REQUIREMENTS}

COPY . .
RUN useradd --create-home appuser \
 && mkdir -p data qdrant_data knowledge artifacts .cache \
 && chown -R appuser /app
USER appuser
EXPOSE 8000
# Apply migrations, seed the demo organization if the database is empty, then serve.
CMD ["sh", "-c", "alembic upgrade head && python -m app.seed && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
