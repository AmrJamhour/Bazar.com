FROM python:3.14-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY app.py database.py ./

EXPOSE 5002

# Threads let a replica accept a message from its peer while its other
# requests are waiting for that same peer (no deadlock).
CMD ["gunicorn", "--bind", "0.0.0.0:5002", "--worker-class", "gthread", "--workers", "2", "--threads", "16", "app:app"]
