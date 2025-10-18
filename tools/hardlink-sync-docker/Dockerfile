# Hardlink Sync Docker - base image
FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_HOME=/app \
    CONFIG_DIR=/data/config \
    LOG_DIR=/data/logs \
    PORT=auto \
    PORT_RANGE=8000-8100 \
    APP_USER=app \
    APP_GROUP=app

# Install required OS packages
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       bash coreutils findutils util-linux jq attr gosu tzdata ca-certificates iproute2 \
    && rm -rf /var/lib/apt/lists/*

# Create app directories
RUN mkdir -p "$APP_HOME" "$CONFIG_DIR" "$LOG_DIR"
WORKDIR $APP_HOME

# Copy application
COPY app/ $APP_HOME/app/
COPY requirements.txt $APP_HOME/

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Add entrypoint
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

# Use a wide port range to support auto-selection
EXPOSE 8000-8100

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
