# Running titan3d

titan3d runs from one command with [uv](https://docs.astral.sh/uv/). Docker is optional.

Without a git checkout, `uv tool install --python 3.14 titan3d` installs the app with its web UI. It keeps `.env` and `output/` in the folder it starts in, so set `TITAN3D_HOME` for a service. The steps below use a git checkout.

**Setting up Titan3D for Signals?** Follow [Titan3D for Signals](#titan3d-for-signals). **Coming from 1.2?** Read [Upgrade to 1.3](#upgrade-to-13). **From 1.1,** read [Upgrade to 1.2](#upgrade-to-12) first; from 1.0.x, also [Upgrade to 1.1](#upgrade-to-11).

## 1. Run with uv (default; Windows, Linux, macOS)

Requirements: **uv**, which fetches Python 3.12 for you. **Node 22+** is needed only to build the UI once. Rasterio and Numba install as binary wheels, so GDAL and a compiler are not required.

```bash
# build the web UI once (and after each frontend change)
cd frontend
npm ci
npm run build

# start API + UI on http://127.0.0.1:8000
cd ../backend
uv sync
uv run titan3d serve
```

- **API-only deployment:** from the repository root, enter `backend/`, run `uv sync`, then `uv run titan3d api serve --host 127.0.0.1 --port 8000`. This serves `/api/v1` and Swagger at `/api/v1/docs`, including when the UI is already built. A frontend build and Node.js are optional for this mode.
- **Network access:** both server commands accept `--host`, `--port` and `--reload`. Use `--host 0.0.0.0` for direct LAN access, or bind to loopback behind nginx for shared deployments. With `APP_ENV=local` nothing asks for a token or password: anyone who can reach the port can use the server.
- **First start:** there are no DEMs yet. Upload GeoTIFF tiles in Setup → Terrain.
- **Data location:** runs, uploads, logs, backups and the SQLite database live in `output/` by default (configurable with `TITAN3D_OUTPUT_DIR`).
- **Development:** run `uv run titan3d serve --reload` in `backend/`, and `npm run dev` in `frontend/`. Vite serves the UI on http://localhost:5173 and proxies `/api` to the backend.

### Settings

Run `uv run titan3d env init` in `backend/` to create the project-root `.env` from [`.env.example`](../.env.example); an existing file is kept unless you pass `--force`. Process environment values take precedence; the legacy `backend/.env` is also read.

| Variable | Default | Meaning |
|---|---|---|
| `APP_ENV` | local | local, staging or production |
| `APP_DEBUG` | True | FastAPI debug mode; destructive database commands require local and debug |
| `TITAN3D_HOME` | repository root, or the current folder for an installed copy | Folder for `.env` and `output/`; environment only |
| `TITAN3D_OUTPUT_DIR` | `<repo>/output` | Uploaded DEMs, run outputs, logs, backups and SQLite database; relative to project root |
| `DB_CONNECTION` | sqlite | sqlite or mysql |
| `DB_HOST`, `DB_PORT` | 127.0.0.1, 3306 | MySQL host and port |
| `DB_DATABASE`, `DB_USERNAME`, `DB_PASSWORD` | unset | Existing MySQL database and its credentials; ignored in SQLite mode |
| `TITAN3D_HOST`, `TITAN3D_PORT` | 127.0.0.1, 8000 | Default listener, overridable with CLI options |
| `TITAN3D_LOG_LEVEL` | INFO | Server log verbosity |
| `TITAN3D_MAX_CONCURRENT_RUNS` | 1 | Parallel simulation workers |
| `TITAN3D_MAX_CELLS` | 5000000 | Largest grid the server accepts, in cells. `titan3d run` has no limit |
| `TITAN3D_MAX_LAHAR_CELLS` | 25000000 | Largest lahar grid the server accepts, in cells |
| `TITAN3D_MAX_RUN_HOURS` | 6 | A run is stopped as failed after this time, not counting the queue; 0 for no limit |
| `TITAN3D_MAX_UPLOAD_FILE_MB`, `TITAN3D_MAX_UPLOAD_FILES` | 1024, 64 | Per-file upload limit and file count limit |
| `APP_TRUSTED_HOSTS` | `["*"]` | Allowed server hostnames or IP addresses, JSON list without ports |
| `APP_CORS_ORIGIN` | `["*"]` | Allowed browser origins, JSON list of scheme, host and port |
| `TITAN3D_API_AUTH` | `none` with `APP_ENV=local`, else `token` | `token`: every request needs an [access token](../wiki/CLI-Reference.md#access-tokens), except liveness and readiness |
| `TITAN3D_BASIC_AUTH_USER` / `TITAN3D_BASIC_AUTH_PASSWORD` | unset | Password for people who use the web page. When both are set, it is accepted next to a token; liveness and readiness remain open |
| `TITAN3D_FRONTEND_DIST` | `<repo>/frontend/dist` | Built UI for combined serving |
| `TITAN3D_NATIVE_TITAN2D_TOOLCHAIN` | `<output>/titan2d-toolchain` | Toolchain of the optional original Titan2D engine, created by [`titan3d titan2d setup`](../wiki/Installation.md#install-the-original-titan2d-engine-optional) |
| `TITAN3D_NATIVE_TITAN2D_IMAGE`, `TITAN3D_NATIVE_TITAN2D_THREADS` | pinned `ubuntu:18.04`, 4 | Optional native runtime image and thread count |

Set `APP_ENV=staging` or `production` and `APP_DEBUG=False` for the corresponding deployments. `APP_TRUSTED_HOSTS` controls request hostnames (wildcard domains such as `*.example.org` are supported); untrusted hosts receive HTTP 400. `APP_CORS_ORIGIN` controls browser origins, with cross-origin credential sharing disabled. In both, every request needs a token or password; see `TITAN3D_API_AUTH`. SQLite stores its catalog at `output/titan3d.db`; MySQL stores its catalog on the configured server. Both use the same output layout, including original uploaded tiles under `dems/<id>/tiles/`. Run one Titan3D server per output directory and database; spawned workers share the selected catalog.

### Database management

Run commands from `backend/`. Local startup applies pending Alembic migrations automatically. For staging or production, run the migration before starting the server.

```bash
uv run titan3d database migrate
uv run titan3d database status
uv run titan3d database check
uv run titan3d database history
uv run titan3d database revision -m "describe change" --autogenerate
```

Stop the API and workers before maintenance. `database drop`, `fresh` and `rollback` require `APP_ENV=local` and `APP_DEBUG=True`, plus confirmation (or `--yes`). They preserve DEMs, run files, unrelated tables and the database container. Dropping a catalog removes the records used to discover previous runs, so save a backup first.

```bash
uv run titan3d database backup
uv run titan3d database restore ../output/backups/titan3d-<timestamp>.zip
```

Backups contain the catalog and managed DEM/run artifacts, including original uploaded tiles and run logs, but no access tokens: create new ones after a restore or transfer. Restore requires empty destination tables, managed artifact folders and a matching schema revision.

To switch engines while preserving records, create two settings files describing the source and destination. Stop the server, create the empty MySQL database when applicable, and run:

```bash
uv run titan3d database transfer --source-env ../.env.sqlite --target-env ../.env.mysql
```

These files use the same variables as `.env`; named transfer files are loaded independently of process environment. If both refer to the same output directory, artifacts are shared. Different output directories cause DEM and run files to be copied. The source is preserved. After verifying the destination, change the active `.env` and restart. Keep database passwords in local, ignored settings files (or outside the repository).

### Moving existing data

Stop all API and worker processes. Copy the previous SQLite catalog and runtime directories to the new root using the explicit migration command:

```bash
uv run titan3d database migrate-output --from ../data --to ../output
```

For the older `backend/data` location, use `--from data`. The destination must be empty of managed records and artifacts. This command upgrades the legacy schema, preserves job ordering and IDs, copies files, and makes managed DEM references relative to the new root. The source stays intact. Configure `TITAN3D_OUTPUT_DIR`, start the server, and verify the DEM list and run downloads.

Existing `TITAN3D_DATA_DIR` overrides remain supported; prefer the new variable. MySQL-backed installations can move their artifact directory while stopped and update `TITAN3D_OUTPUT_DIR`.

### Keep it running as a service (optional)

- **Windows** ([NSSM](https://nssm.cc/)): set the service to start `uv` in the `backend` folder:
  ```
  nssm install titan3d "C:\Users\<you>\.local\bin\uv.exe" "run titan3d serve"
  nssm set titan3d AppDirectory D:\Projects\titan3d\backend
  ```
- **Linux** (systemd): create `/etc/systemd/system/titan3d.service`:
  ```ini
  [Service]
  WorkingDirectory=/opt/titan3d/backend
  ExecStart=/usr/local/bin/uv run titan3d serve
  Restart=on-failure
  User=titan3d
  [Install]
  WantedBy=multi-user.target
  ```

For API-only services, replace `titan3d serve` with `titan3d api serve` in the service command. Both listen on `127.0.0.1`, for nginx or Signals on the same computer. Add `--host 0.0.0.0` only to accept other computers directly, and then set `APP_ENV=production`.

Runs execute in separate worker processes. A run that is in progress when the server stops is marked *interrupted*. Restart it from **Run again** in the UI or `POST /api/v1/simulations/{id}/duplicate`.

## 2. Docker (optional)

```bash
cp deploy/.env.example deploy/.env    # optional: password, limits
docker compose -f deploy/docker-compose.yml build
docker compose -f deploy/docker-compose.yml run --rm titan3d titan3d database migrate
docker compose -f deploy/docker-compose.yml up -d
```

The image runs with `APP_ENV=production`, so it needs credentials:

- **For the web page,** set `TITAN3D_BASIC_AUTH_USER` and `TITAN3D_BASIC_AUTH_PASSWORD` in `deploy/.env`.
- **For Signals or another program,** create a token, and use the API-only `command` in `docker-compose.yml`:

```bash
docker compose -f deploy/docker-compose.yml exec titan3d titan3d token create --name signals
```

The port is open only on `127.0.0.1` of the Docker host. If Signals runs in a container too, connect both to one Docker network and use `http://titan3d:8000`; `APP_TRUSTED_HOSTS` must then allow `titan3d`.

The [original Titan2D engine](../wiki/Installation.md#install-the-original-titan2d-engine-optional) does not work in this image, because the container has no Docker of its own. Run titan3d with uv when you need it.

The image builds the frontend and serves API + UI on port 8000. Output and uploaded DEMs persist in the `titan3d-output` volume.

For a previous Docker deployment, stop the old service and identify the
previous volume name with `docker volume ls`. Mount it alongside the new
volume at its original path for the offline migration:

```bash
docker compose -f deploy/docker-compose.yml run --rm -v <old-volume>:/app/data titan3d titan3d database migrate-output --from /app/data --to /app/output
```

Keep the old volume until the new catalog and files have been verified.
For MySQL from Docker, configure a reachable database host (for a host-local
server on Docker Desktop, use `host.docker.internal`). Adjust the output mount
if you change the container output path.

### MySQL integration tests

Use a disposable MySQL 8.4 container bound to 127.0.0.1:3307. The following
credentials are for testing only:

```bash
docker run -d --rm --name titan3d-mysql-test -p 127.0.0.1:3307:3306 -e MYSQL_ROOT_PASSWORD=titan3d-root-test-only -e MYSQL_DATABASE=titan3d_test -e MYSQL_USER=titan3d_test -e MYSQL_PASSWORD=titan3d-test-only mysql:8.4
```

From `backend/`, set `TITAN3D_TEST_MYSQL=1` and
`TITAN3D_TEST_MYSQL_PASSWORD=titan3d-test-only`, then run `uv run pytest`.
The test database name must end in `_test`.
Optional test variables are `TITAN3D_TEST_MYSQL_HOST`, `_PORT`, `_DATABASE` and
`_USERNAME` (with the same prefix). Stop the test container with
`docker stop titan3d-mysql-test` when finished. CI provides the same test
service.

## nginx

For a shared server, run titan3d on `127.0.0.1:8000` and put nginx in front for TLS, large uploads, and static caching. A complete reference configuration is in [deploy/nginx.conf.example](nginx.conf.example).

1. **Build and run the app** on the server (Linux example, repository in `/opt/titan3d`):
   ```bash
   cd /opt/titan3d/frontend && npm ci && npm run build
   cd /opt/titan3d/backend && uv sync
   ```
   Keep `uv run titan3d serve` (bound to 127.0.0.1) running with the systemd unit [above](#keep-it-running-as-a-service-optional).
2. **Install the site:**
   ```bash
   sudo cp /opt/titan3d/deploy/nginx.conf.example /etc/nginx/sites-available/titan3d
   sudo ln -s /etc/nginx/sites-available/titan3d /etc/nginx/sites-enabled/
   # edit server_name, certificate paths and /opt/titan3d paths, then:
   sudo nginx -t && sudo systemctl reload nginx
   ```
3. **TLS:** `sudo certbot --nginx -d titan3d.example.org`. For an HTTP-only intranet, use the commented `listen 80` server at the end of the example instead.
4. **Access:** set `APP_ENV=production`. Then create a token for each program, and set `TITAN3D_BASIC_AUTH_USER` and `TITAN3D_BASIC_AUTH_PASSWORD` for people. Do not add nginx's `auth_basic`: it uses the same `Authorization` header as the token, so programs could not sign in.

   `/api/v1/health` and `/api/v1/health/ready` stay open. Restrict detailed system diagnostics and cache administration to the administrator network. Configure trusted hostnames, browser origins and rate limits as described in [External API access](#external-api-access).

What the example takes care of:

| Setting | Why |
|---|---|
| `client_max_body_size 4g`, `client_body_timeout 600s`, `proxy_request_buffering off` | Multi-file DEM uploads (up to 1 GB per file by default) stream straight to the app. |
| `proxy_read_timeout 600s` | The first request for a result or preview bundle builds it, which can take a while for large runs. |
| `location /assets/` with `immutable` caching; `location /` with `try_files … /index.html` and `no-cache` | nginx serves the built UI directly: hashed bundles are cached forever, while `index.html` always revalidates after a rebuild. This is optional, because the app can serve `frontend/dist` itself. |
| `location /api/` → `http://127.0.0.1:8000` | API, uploads and downloads go to the app. |
| `gzip on` for static types | API JSON is already gzipped by the app, and playback bundles are served pre-compressed; nginx does not re-compress them. |

titan3d must be served at the root of a domain or subdomain. A sub-path such as `/titan3d/` is not supported.

## UI and API on different addresses

By default the UI calls the API on its own address, which is the simplest and safest setup. To serve them apart, build the UI with the API's address (without `/api/v1`):

```bash
cd frontend
VITE_API_BASE_URL=https://api.example.org npm run build
```

In PowerShell, set `$env:VITE_API_BASE_URL` first, or put the variable in `frontend/.env`. On the API server, allow the UI's address with `APP_CORS_ORIGIN=["https://titan3d.example.org"]`. Neither the password nor a token works across addresses, because the page sends no credentials to the other address. So this needs `TITAN3D_API_AUTH=none` and access restricted by network; otherwise keep one address. An `https` page cannot call an `http` API.

When the API stops answering, the UI says so at the top of the page, keeps the setup in the browser and continues when the API is back.

## Titan3D for Signals

Signals signs its own users in and calls Titan3D from its backend. Titan3D accepts nobody else: every request needs the token of Signals. By default both run on the same server.

1. **Install and configure.** From the repository root:

   ```bash
   cd backend
   uv sync
   uv run titan3d env init
   ```

   In `.env`, set:

   ```dotenv
   APP_ENV=production
   APP_DEBUG=False
   APP_TRUSTED_HOSTS=["127.0.0.1","localhost"]
   APP_CORS_ORIGIN=[]
   ```

2. **Create the database and the token.** The token is shown once. Store it as a secret in Signals.

   ```bash
   uv run titan3d database migrate
   uv run titan3d token create --name signals
   ```

3. **Start the API,** or [install it as a service](#keep-it-running-as-a-service-optional) with `titan3d api serve`:

   ```bash
   uv run titan3d api serve
   ```

4. **Check it.** The first request must answer `ready`, the second `401`, and the third the queue:

   ```bash
   curl http://127.0.0.1:8000/api/v1/health/ready
   curl -i http://127.0.0.1:8000/api/v1/queue
   curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/queue
   ```

Signals [renews its token](../wiki/API-Reference.md#token) by itself. If it was off until the token expired, or the token leaked, run `titan3d token revoke signals` and `titan3d token create --name signals`.

### Signals on another server

A token sent over plain HTTP can be read on the way. So, in addition:

- Use a private network between the two servers, and put [nginx](#nginx) with HTTPS in front of Titan3D. Titan3D itself keeps listening on `127.0.0.1`.
- Let the firewall accept port 443 only from the Signals server, or use the `allow` and `deny` lines in `nginx.conf.example`.
- Add the host name that Signals uses to `APP_TRUSTED_HOSTS`.

## Upgrade to 1.3

Install 1.3, build the web page again if you use a git checkout, and restart the server. The database does not change, and backups made with 1.2 still work.

- Lahars calculated by 1.2 have no cross-sections. Run them again to get them; their zones stay the same.
- Joining DEM tiles needs about a third of the memory.
- [Chance maps](../wiki/Laharz.md#chance-maps) run many lahars in threads, on all but two CPUs at most. They can take up to 1 GB more memory.

## Upgrade to 1.2

1. Stop the server and copy the whole output folder. For MySQL, also dump the database. This copy is your way back: **1.2 cannot restore a backup that `titan3d database backup` made with 1.1**.
2. Install 1.2, and build the web page again if you use a git checkout.
3. Run `titan3d database migrate`. With `APP_ENV=local`, the server does this when it starts. Your terrain, runs and tokens stay.
4. Start the server and make a new backup.

[Lahars](../wiki/Laharz.md) of up to 25 million cells need about 1.6 GB of memory. On a small server, lower `TITAN3D_MAX_LAHAR_CELLS` in `.env`. DEM uploads are checked more strictly; DEMs that are already stored stay as they are.

## Upgrade to 1.1

1. Stop the server and copy the whole output folder. For MySQL, also dump the database. This copy is your way back: **1.1 cannot restore a backup that `titan3d database backup` made with 1.0.x**.
2. Install 1.1, and build the web page again if you use a git checkout.
3. Run `titan3d database migrate`. With `APP_ENV=local`, the server does this when it starts. With Docker, build the image again and use the `run --rm` command of [section 2](#2-docker-optional). Your terrain and runs stay.
4. With `APP_ENV=staging` or `production`, choose who may enter: create a token for each program, set the Basic Auth user and password for people, or set `TITAN3D_API_AUTH=none` if something else protects the server. Remove `auth_basic` from nginx.
5. With Docker, the port is now open only on `127.0.0.1`. Change `ports` in `docker-compose.yml` to accept other computers.
6. Start the server and make a new backup.

Programs that read `GET /api/v1/simulations` must change: it now returns [pages of short entries](../wiki/API-Reference.md#list-simulations). Grids of more than 5 million cells and runs of more than 6 hours need higher limits in `.env`.

## External API access

For other programs and collaborators, expose the versioned API via nginx with HTTPS and one token each. First configure the project-root `.env` for the chosen database and deployment host. Example access settings:

```dotenv
APP_ENV=production
APP_DEBUG=False
APP_TRUSTED_HOSTS=["api.example.org","localhost","127.0.0.1"]
APP_CORS_ORIGIN=["https://dashboard.example.org"]
```

Create a token for each program with `titan3d token create --name NAME`. For a dedicated external API hostname, remove the static UI root and assets location from the nginx example, set the root location to return 404, and retain the `/api/` proxy and exact health locations. Restrict `/api/v1/system` and its cache-management route to the administrator network using nginx access rules.

Migrate the configured database and start the server on the local interface from `backend/`:

```bash
uv sync
uv run titan3d database migrate
uv run titan3d api serve --host 127.0.0.1 --port 8000
```

When nginx serves the built UI, the API-only backend can also handle its requests. The combined server remains available for deployments that serve the UI directly from FastAPI.

Verify the deployed service using its public HTTPS hostname.

```bash
curl -i https://api.example.org/api/v1/health
curl -i https://api.example.org/api/v1/health/ready
curl -H "Authorization: Bearer $TOKEN" https://api.example.org/api/v1/queue
```

Swagger is served at `/api/v1/docs`. The liveness and readiness probes are `/api/v1/health` and `/api/v1/health/ready`. The latter returns 503 until the dispatcher successfully polls the database or when polling becomes unhealthy. Unversioned API paths return 404 after upgrading, so update external clients and rebuild the UI. Replace the retired CORS variable with `APP_CORS_ORIGIN`. Authenticated clients can read `/api/v1/queue` for fresh aggregate job statistics. Use nginx request rate limits appropriate to the deployment, along with `TITAN3D_MAX_CONCURRENT_RUNS` and upload limits. Run a single API process per catalog and output directory.

For example, add an administrator-only system location to the HTTPS server in
`nginx.conf.example` (substitute the administrator network for 192.0.2.0/24):

```nginx
location /api/v1/system {
    allow 192.0.2.0/24;
    deny all;
    proxy_set_header Host $host;
    proxy_pass http://titan3d_app;
}
```

To rate-limit normal API traffic, define a shared rate zone in nginx's `http`
context and reference it in the existing `location /api/` block. Adjust the
example rate and burst to match the expected client polling load.

```nginx
# http context
limit_req_zone $binary_remote_addr zone=titan3d_api:10m rate=10r/s;

# location /api/ context
limit_req zone=titan3d_api burst=20 nodelay;
limit_req_status 429;
```
