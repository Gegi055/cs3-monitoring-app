# CS3 Task 1 + Task 2 + Task 3 + Task 4 — Monitoring Web Frontend, Entra ID Auth, Containerization, CI/CD + Azure Deployment

Implements REQ-S2P3-01 (frontend) and REQ-S2P3-02 (Entra ID auth). Builds
directly on the CS2-IN-NCB monitoring API, no new data store, no write path
added. Note: the real CS2-IN-NCB database turned out to be Azure SQL, not
Postgres as an earlier offline draft assumed. `api/app.py` and `api/schema.sql`
have been rewritten for Task 4 to actually target Azure SQL Database
(`pyodbc` + the Microsoft ODBC Driver 18, T-SQL instead of Postgres syntax),
matching what's really provisioned rather than the earlier draft's
assumption. The real backend is built and pushed to ACR automatically by the
GitHub Actions workflow below, then deployed to Azure Container Apps
alongside the frontend.

## What's in here

- `frontend/app.py` — the Flask frontend. Reads from the monitoring API
  server-side (the API key never reaches the browser) and renders a
  dashboard plus a per-host history page. Every data-showing route is
  wrapped in `@login_required`.
- `frontend/auth.py` — Entra ID sign-in via MSAL's confidential-client
  Authorization Code flow: `/login` starts it, `/getAToken` is the redirect
  URI that completes it, `/logout` clears the session and signs out of
  Entra ID too. `current_user_role()` reads the signed-in user's App Role
  claim; until App Roles are actually assigned (full RBAC is out of scope
  for this case study) everyone who signs in is a "viewer".
- `api/app.py` — the CS2-IN-NCB API, plus `GET /api/v1/systems` (added for
  CS3, so the frontend doesn't have to hardcode hostnames) and, for Task 4,
  a full rewrite of the database layer from `psycopg2`/Postgres to
  `pyodbc`/T-SQL so it actually matches the real Azure SQL Database. This is
  the real source now, not just a reference copy: the GitHub Actions
  workflow below builds this file's image and deploys it.
- `api/schema.sql`, `api/seed_demo_data.sql` — T-SQL schema and local-only
  demo data, run automatically on every container start by `api/init_db.py`
  (idempotent, safe to re-run). `init_db.py` also creates the target
  database itself first if it doesn't exist yet (SQL Server has no
  Postgres-style auto-create-on-boot), which works the same way against the
  local Compose container and the real Azure SQL logical server.
- `CS3_Task1_UseCaseDiagram.png` — Task 1's use case diagram. Two actors:
  "IT Staff (Viewer)" (real, today) and "IT Admin" (dashed, future RBAC) -
  the `current_role()` / `require_role()` seam this points at is now wired
  to real Entra ID claims instead of a hardcoded string.
- `frontend/Dockerfile` follows the real deployed backend image's original
  convention (gunicorn bound to `0.0.0.0:8000`, `/app` as the working
  directory). `api/Dockerfile` keeps that same base but adds the ODBC driver
  install and an `entrypoint.sh` that applies the schema before gunicorn
  starts, a deliberate, documented deviation (see the Dockerfile's own
  comment) now that the API actually talks to a real database on boot.
- `docker-compose.yml`, `.env.example` (repo root) — brings up a real local
  SQL Server container (same engine as the real Azure SQL Database, seeded
  from `api/schema.sql` plus `api/seed_demo_data.sql`, local-demo-only data,
  never touches the real Azure SQL database), this copy of the API, and the
  frontend, wired together. This is what actually turns the "unreachable"
  banner green on your own machine without needing any Azure access.
- `.github/workflows/build-and-push.yml` — builds both images and pushes
  them to `acrmon` on every push to `main`, authenticating to Azure via
  OIDC (a federated credential, no stored Azure secret in GitHub at all).

## Setting up Entra ID (do this once, in Cloud Shell)

```bash
TENANT_ID=$(az account show --query tenantId -o tsv)
echo "Tenant ID: $TENANT_ID"

APP_ID=$(az ad app create \
  --display-name "CS3-Monitoring-Frontend" \
  --sign-in-audience AzureADMyOrg \
  --web-redirect-uris "http://localhost:5050/getAToken" \
  --query appId -o tsv)
echo "App (client) ID: $APP_ID"

az ad sp create --id $APP_ID

CLIENT_SECRET=$(az ad app credential reset --id $APP_ID --query password -o tsv)
echo "Client secret (shown once - save it now): $CLIENT_SECRET"
```

Once the frontend has a real Azure URL (after Task 4's deployment), add that
redirect URI too, rather than replacing the localhost one:

```bash
az ad app update --id $APP_ID --web-redirect-uris \
  "http://localhost:5050/getAToken" "https://<the-real-url>/getAToken"
```

## Running it locally (plain Flask, no containers)

1. In `frontend/`:
   ```
   cp .env.example .env
   python -c "import secrets; print(secrets.token_hex(32))"   # paste into FLASK_SECRET_KEY
   # fill in ENTRA_TENANT_ID / ENTRA_CLIENT_ID / ENTRA_CLIENT_SECRET from above
   pip install -r requirements.txt
   python app.py
   ```
2. Visit `http://localhost:5050/` - you'll be bounced to a real Microsoft
   sign-in page, sign in with your Fontys account, and land back on the
   dashboard. The dashboard itself will show "unreachable" / no hosts here,
   since nothing is running on `http://localhost:5000` in this mode - that's
   expected, this way only proves the login flow end-to-end. Run it via
   Docker Compose instead (below) to see the dashboard with real data.

Note on sessions: the default Flask session is a signed cookie held
entirely in the browser, capped at roughly 4KB. MSAL's serialized token
cache alone runs past that, so without `Flask-Session` the browser silently
drops the cookie and every request looks logged-out, an endless bounce back
to the Microsoft account picker with no visible error anywhere. `app.py`
configures server-side (filesystem) sessions for exactly this reason - the
browser only ever holds a small session ID.

## Running it with Docker Compose (Task 3, REQ-S2P3-03)

```
cp .env.example .env
# fill in the same 4 ENTRA_* / FLASK_SECRET_KEY values as above
docker compose up --build
```

Then visit `http://localhost:5050/` the same way. This brings up a real
local SQL Server container (seeded with a small demo dataset, see
`api/seed_demo_data.sql`), the API, and the frontend, so the dashboard
actually shows data this time, "API/database status" turns green and
`MON01` shows up with real readings. This never touches the real Azure SQL
database, it's a local stand-in that runs the same DB engine so
containerization can be demonstrated and tested without needing any Azure
access.

`docker compose down -v` tears it back down, including the SQL Server
data volume, so a re-run always starts from the same seeded state.

## CI/CD and the real Azure deployment (Task 4, REQ-S2P4)

- GitHub Actions (`.github/workflows/build-and-push.yml`) builds the
  frontend and API images from this repo and pushes both to `acrmon` on
  every push to `main`, authenticating to Azure via a federated credential
  (OIDC) rather than a stored secret.
- Both containers are deployed to Azure Container Apps, VNet-injected into
  `Spoke_Monitoring` (same VNet as the SQL private endpoint, subnet
  `container-apps`, `10.1.3.0/24`), so the API reaches the real Azure SQL
  Database over the private endpoint already set up for CS3, with no extra
  peering needed.
- `api/init_db.py` applies the schema (and creates the database itself, if
  it doesn't exist yet) against whatever `DB_HOST`/`DB_NAME` it's pointed
  at, so the same container image bootstraps the real Azure SQL Database
  the first time it starts there, no separate manual migration step.

## What's deliberately not here yet

- Role assignment - the Entra ID app registration above has no App Roles
  defined yet, so `current_user_role()` always returns "viewer" for anyone
  who signs in. The seam for assigning real roles is there, just unused.
