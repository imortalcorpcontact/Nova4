FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY app/backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY app/backend/nova_api ./nova_api

EXPOSE 8000
CMD ["uvicorn", "nova_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
