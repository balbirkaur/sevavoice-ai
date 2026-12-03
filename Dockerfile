
FROM python:3.11-slim

# Prevent Python from writing bytecode
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PORT=8080

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source
COPY app/ ./app/
COPY static/ ./static/
COPY data/ ./data/

# Create directory for SQLite database
RUN mkdir -p /app/data

# Cloud Run listens on port 8080
EXPOSE 8080

# Start FastAPI
CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT}
