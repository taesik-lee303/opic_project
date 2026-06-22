FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY live_app/backend/requirements.txt /app/live_app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/live_app/backend/requirements.txt

COPY . /app

CMD ["python", "-m", "uvicorn", "live_app.backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
