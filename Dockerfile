FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PROTOTYPE_DIR=/app/prototype

WORKDIR /app

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app/ ./app/
COPY frontend/prototype/*.html frontend/prototype/*.css frontend/prototype/*.js frontend/prototype/example.csv ./prototype/
COPY frontend/mvp/ ./mvp/
COPY database/schema.sql migrations/*.sql ./sql/

EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-8000}\""]
