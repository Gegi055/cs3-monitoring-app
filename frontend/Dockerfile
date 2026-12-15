# CS3 Task 3 - frontend container (REQ-S2P3-03)
#
# Mirrors the real backend image's own convention exactly (confirmed by
# inspecting acrmon.azurecr.io/monitoring-app:v1's config directly via the
# registry API: no entrypoint, gunicorn bound to 0.0.0.0:8000, /app as the
# working directory) so both containers in this submission follow the same
# pattern rather than two different ones.

FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["gunicorn", "--bind=0.0.0.0:8000", "--workers=2", "--access-logfile=-", "--error-logfile=-", "app:app"]
