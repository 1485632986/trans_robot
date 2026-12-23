# Gateway image: FastAPI + paho-mqtt + PyYAML on a slim Python 3.11 base.
# Build context MUST be the repository root (compose uses context: ..),
# so the code paths below are prefixed with gateway/.
# The scene file (scene.yaml) is intentionally NOT copied into the image:
# it is bind-mounted read-only by docker-compose at /app/config/scene.yaml.
FROM python:3.11-slim

# Set to 1 to build with the Tsinghua PyPI mirror (CN networks), 0 for pypi.org.
ARG USE_CN_MIRROR=0
ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencies first for layer caching between code-only rebuilds.
COPY gateway/requirements.txt /app/requirements.txt
RUN if [ "$USE_CN_MIRROR" = "1" ]; then \
        pip install --index-url https://pypi.tuna.tsinghua.edu.cn/simple -r /app/requirements.txt; \
    else \
        pip install -r /app/requirements.txt; \
    fi

# Application code only; runtime data (snapshots, scene) comes from volumes.
COPY gateway/app /app/app

EXPOSE 8000

# REST and WebSocket share port 8000 (uvicorn serves the ASGI app).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
