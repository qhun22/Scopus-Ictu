FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
RUN pip install . \
    && groupadd --gid 10001 scopus \
    && useradd --uid 10001 --gid scopus --no-create-home scopus \
    && mkdir -p /app/data/snapshots /app/data/raw_scopus /app/data/online \
    && chown -R scopus:scopus /app/data
COPY alembic ./alembic
COPY alembic.ini ./
COPY scripts ./scripts
USER 10001:10001
EXPOSE 8000
# One worker: startup recovery and in-process import jobs must not race each other.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
