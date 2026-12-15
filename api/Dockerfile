# CS3 Task 3/4 - backend container (REQ-S2P3-03)
#
# Starts from the same base as the real deployed image (python:3.12-slim,
# gunicorn bound to 0.0.0.0:8000, /app as the working directory, confirmed by
# inspecting acrmon.azurecr.io/monitoring-app:v1's own config via the registry
# API). Two additions on top of that:
#
#   1. The Microsoft ODBC Driver 18 for SQL Server, which pyodbc needs to
#      reach the real Azure SQL Database (Task 4's DB engine, not Postgres).
#   2. entrypoint.sh, which applies/verifies the database schema (init_db.py,
#      safely idempotent) before gunicorn starts taking requests. That's a
#      deliberate change from "no entrypoint": the schema has to exist before
#      the API can do anything useful against either the local Compose DB or
#      the real Azure SQL Database, and this way nothing outside the
#      container needs to run a migration step by hand.

FROM python:3.12-slim

# Install the Microsoft ODBC Driver 18 for SQL Server (required by pyodbc).
# Microsoft has no repo for Debian "trixie" (this base image's actual OS) yet,
# so this deliberately uses their "bookworm" (Debian 12) repo instead, the
# standard workaround, and writes the source line directly rather than
# patching Microsoft's own prod.list file, which already ships its own
# [arch=...] bracket and breaks if a second [signed-by=...] bracket gets
# appended next to it instead of merged into it.
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl gnupg2 ca-certificates \
    && curl -sSL https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg \
    && echo "deb [arch=amd64,arm64,armhf signed-by=/usr/share/keyrings/microsoft-prod.gpg] https://packages.microsoft.com/debian/12/prod bookworm main" > /etc/apt/sources.list.d/mssql-release.list \
    && apt-get update \
    && ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18 unixodbc-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chmod +x entrypoint.sh

EXPOSE 8000

CMD ["./entrypoint.sh"]
