# CS3 Task 3 - backend container (REQ-S2P3-03)
#
# This reference copy of the API is containerized the same way the real
# deployed image already is: no entrypoint, gunicorn bound to 0.0.0.0:8000,
# /app as the working directory (confirmed by inspecting
# acrmon.azurecr.io/monitoring-app:v1's own config directly via the registry
# API). Building this Dockerfile does not replace that real image, it exists
# so this reference copy of the API can run locally under Docker Compose for
# development and testing.

FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["gunicorn", "--bind=0.0.0.0:8000", "--workers=2", "--access-logfile=-", "--error-logfile=-", "app:app"]
