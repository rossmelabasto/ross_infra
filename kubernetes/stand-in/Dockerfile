FROM python:3.14-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py manage.py ./
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8000
CMD ["gunicorn", "app:app", "--bind=0.0.0.0:8000", "--workers=1", "--threads=8", "--graceful-timeout=25", "--worker-tmp-dir=/tmp"]
