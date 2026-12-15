FROM python:3.14-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY app.py cache.py balancer.py ./

EXPOSE 5000

# Docker asks "can you serve requests?", not only "are you running?"
# The image has no curl, so Python makes the request.
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:5000/health', timeout=2)"

# One process, so there is only one in-memory cache.
# Threads let it serve many requests at the same time.
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--worker-class", "gthread", "--workers", "1", "--threads", "64", "app:app"]
