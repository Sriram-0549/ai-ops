# Stage 1: install Python packages
FROM python:3.13-slim AS build
WORKDIR /src
RUN python -m venv /venv
COPY pyproject.toml ./
COPY app ./app
# httpx is added here because pyproject.toml lists it only as a dev package
RUN /venv/bin/pip install --no-cache-dir . "httpx>=0.28.0,<1.0.0"

# Stage 2: small runtime image (runs as non-root, port 8000)
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/venv/bin:$PATH"
WORKDIR /app
RUN useradd --uid 10001 --no-create-home appuser
COPY --from=build /venv /venv
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
USER 10001
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
