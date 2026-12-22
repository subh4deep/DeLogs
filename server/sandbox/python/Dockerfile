FROM python:3.12.8-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --gid 10001 sandbox && \
    useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin sandbox && \
    mkdir -p /opt/runner /workspace && \
    chown 10001:10001 /workspace

RUN pip install --no-cache-dir pytest==8.3.4

COPY runner.py /opt/runner/runner.py
RUN chmod 0444 /opt/runner/runner.py

WORKDIR /workspace
USER 10001:10001

ENTRYPOINT ["python", "/opt/runner/runner.py"]
