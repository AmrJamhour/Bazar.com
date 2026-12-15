FROM python:3.14-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY app.py database.py ./

EXPOSE 5001

# Docker asks "can you serve requests?", not only "are you running?"
# The image has no curl, so Python makes the request.
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:5001/health', timeout=2)"

# Threads let a replica accept a message from its peer while its other
# requests are waiting for that same peer (no deadlock).
CMD ["gunicorn", "--bind", "0.0.0.0:5001", "--worker-class", "gthread", "--workers", "2", "--threads", "16", "app:app"]
