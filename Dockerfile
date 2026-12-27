# Production image: gunicorn serving the Flask app as a non-root user.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN useradd --create-home --uid 10001 app
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY migrations ./migrations
RUN mkdir -p /srv/uploads && chown app:app /srv/uploads

USER app
ENV UPLOAD_DIR=/srv/uploads FLASK_APP=app.wsgi:app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"

# Worker processes come from WEB_CONCURRENCY (default 3); each runs 4 threads so a worker
# keeps serving while another request waits on the database.
ENV WEB_CONCURRENCY=3
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--worker-class", "gthread", "--threads", "4", \
     "--timeout", "30", "--access-logfile", "-", "app.wsgi:app"]
