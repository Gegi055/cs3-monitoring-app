#!/bin/sh
set -e

# Apply/verify the schema before serving any requests (idempotent, see init_db.py).
python init_db.py

exec gunicorn --bind=0.0.0.0:8000 --workers=2 --access-logfile=- --error-logfile=- app:app
