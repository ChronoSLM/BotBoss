FROM python:3.12-slim

# Install system dependencies (git is required for Devboss)
RUN apt-get update && apt-get install -y \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy the poetry/pip project files
COPY requirements.txt* pyproject.toml* /app/

# Install dependencies (assuming pip install for standard setups, modify if using poetry)
RUN pip install --no-cache-dir .

# Copy the application source code
COPY devboss /app/devboss
COPY config.example.yaml /app/config.yaml

# Create volumes for persisting data
VOLUME ["/root/.devboss"]

# Expose the dashboard/webhook server port
EXPOSE 8000

# Set environment variables
ENV PYTHONUNBUFFERED=1
ENV DEVBOSS_TELEGRAM_BOT_TOKEN=""
ENV GITHUB_TOKEN=""

CMD ["devboss", "server", "--host", "0.0.0.0", "--port", "8000"]
