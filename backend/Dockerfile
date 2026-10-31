FROM python:3.13-slim-bookworm@sha256:281d39ff02e3b389401586134ff9e6572954687822a58055ec07a60ded4e0b7f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src

RUN groupadd --gid 10001 aegis \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin aegis

WORKDIR /app

COPY requirements-resolved.txt ./requirements-resolved.txt
RUN python -m pip install --requirement requirements-resolved.txt

COPY --chown=10001:10001 src ./src

USER 10001:10001

EXPOSE 8000

CMD ["uvicorn", "aegis_nexus.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--proxy-headers"]

