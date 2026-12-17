# Image chung cho agent-api và sandbox-runner.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY agent-requirements.txt .
RUN pip install -r agent-requirements.txt
COPY common ./common
COPY agent-api ./agent_api
COPY sandbox-runner ./sandbox_runner
RUN useradd -u 10001 -m app
USER app
EXPOSE 8000
