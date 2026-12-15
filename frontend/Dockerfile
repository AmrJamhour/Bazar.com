FROM python:3.14-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY app.py cache.py balancer.py ./

EXPOSE 5000

# One process, so there is only one in-memory cache.
# Threads let it serve many requests at the same time.
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--worker-class", "gthread", "--workers", "1", "--threads", "64", "app:app"]
