FROM docker.io/library/python:3.12-slim-bookworm@sha256:1475c4f5b6bcb7d35e57661d6f5d7429ec4041275633c15f2b49350ac898276d
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check --only-binary=:all: -r requirements.txt \
    && groupadd --gid 1000 virage && useradd --uid 1000 --gid 1000 --create-home virage \
    && install -d -o virage -g virage /vault
COPY server/*.py ./server/
USER 1000:1000
EXPOSE 8080
# Gunicorn binds to 0.0.0.0:$PORT. The in-memory SQLite writer must be unique.
CMD ["gunicorn", "--workers", "1", "--threads", "2", "--timeout", "65", "--graceful-timeout", "60", "server.cloud:application()"]
