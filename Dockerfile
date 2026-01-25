# Deribit Options Analysis System
# Docker Image

FROM python:3.11-slim

WORKDIR /app

# System dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Application code
COPY . .

# Create data directories
RUN mkdir -p data logs

# Environment
ENV PYTHONUNBUFFERED=1
ENV STREAMLIT_SERVER_PORT=8520
ENV STREAMLIT_SERVER_HEADLESS=true

# Expose port
EXPOSE 8520

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8520/_stcore/health || exit 1

# Run dashboard
CMD ["streamlit", "run", "dashboard.py", "--server.port=8520", "--server.address=0.0.0.0"]
