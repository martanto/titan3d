# API Reference

How to use Titan3D from another program, such as the Signals backend: upload terrain, submit a simulation, follow it and read the results.

The examples are real responses from Titan3D 1.0.0 to 1.3.0, with long parts shortened and numbers rounded. The same interface is described in Swagger at `/api/v1/docs` and in [`backend/openapi.json`](../backend/openapi.json).

## Contents

**Start here:** [Connect](#connect) · [Typical workflow](#typical-workflow) · [Errors](#errors)

**[Health](#health)**

| Method | Path | Action |
|---|---|---|
| `GET` | `/health` | [Check the service](#check-the-service) |
| `GET` | `/health/ready` | [Check readiness](#check-readiness) |

**[Queue](#queue)**

| Method | Path | Action |
|---|---|---|
| `GET` | `/queue` | [Get the queue status](#get-the-queue-status) |

**[Token](#token)**

| Method | Path | Action |
|---|---|---|
| `GET` | `/token` | [Check your token](#check-your-token) |
| `POST` | `/token/refresh` | [Renew your token](#renew-your-token) |

**[DEMs](#dems)**

| Method | Path | Action |
|---|---|---|
| `GET` | `/dems` | [List DEMs](#list-dems) |
| `POST` | `/dems` | [Upload a DEM](#upload-a-dem) |
| `GET` | `/dems/{dem_id}` | [Get a DEM](#get-a-dem) |
| `DELETE` | `/dems/{dem_id}` | [Delete a DEM](#delete-a-dem) |
| `GET` | `/dems/{dem_id}/preview` | [Get a terrain preview](#get-a-terrain-preview) |
| `PUT` | `/dems/{dem_id}/material` | [Set the material map](#set-the-material-map) |
| `DELETE` | `/dems/{dem_id}/material` | [Remove the material map](#remove-the-material-map) |
| `POST` | `/dems/examples/colima` | [Add the Colima example](#add-the-colima-example) |

**[Scenarios](#scenarios)**

| Method | Path | Action |
|---|---|---|
| `GET` | `/scenarios/default` | [Get the default scenario](#get-the-default-scenario) |
| `GET` | `/scenarios/presets` | [Get the grid presets](#get-the-grid-presets) |
| `POST` | `/scenarios/estimate` | [Estimate a scenario](#estimate-a-scenario) |
| `POST` | `/scenarios/export` | [Export a scenario as YAML](#export-a-scenario-as-yaml) |
| `POST` | `/scenarios/import` | [Import a scenario from YAML](#import-a-scenario-from-yaml) |

**[Simulations](#simulations)**

| Method | Path | Action |
|---|---|---|
| `POST` | `/simulations` | [Submit a simulation](#submit-a-simulation) |
| `GET` | `/simulations` | [List simulations](#list-simulations) |
| `GET` | `/simulations/{job_id}` | [Get a simulation](#get-a-simulation) |
| `GET` | `/simulations/{job_id}/frames` | [Get the statistics over time](#get-the-statistics-over-time) |
| `GET` | `/simulations/{job_id}/frames/{k}/map` | [Get the map of one state](#get-the-map-of-one-state) |
| `GET` | `/simulations/{job_id}/result` | [Get the result grids](#get-the-result-grids) |
| `GET` | `/simulations/{job_id}/files/{name}` | [Download a file](#download-a-file) |
| `POST` | `/simulations/{job_id}/cancel` | [Cancel a simulation](#cancel-a-simulation) |
| `POST` | `/simulations/{job_id}/duplicate` | [Run a simulation again](#run-a-simulation-again) |
| `DELETE` | `/simulations/{job_id}` | [Delete a simulation](#delete-a-simulation) |

**[Lahars](#lahars)**

| Method | Path | Action |
|---|---|---|
| `POST` | `/lahars/preview` | [Preview a lahar](#preview-a-lahar) |
| `POST` | `/lahars/points` | [Read starting points from a file](#read-starting-points-from-a-file) |
| `POST` | `/lahars/export` | [Export a lahar as YAML](#export-a-lahar-as-yaml) |
| `POST` | `/lahars/import` | [Import a lahar from YAML](#import-a-lahar-from-yaml) |
| `POST` | `/lahars` | [Submit a lahar](#submit-a-lahar) |
| `GET` | `/lahars` | [List lahars](#list-lahars) |
| `GET` | `/lahars/{job_id}` | [Get a lahar](#get-a-lahar) |
| `GET` | `/lahars/{job_id}/result` | [Get the zones](#get-the-zones) |
| `GET` | `/lahars/{job_id}/section` | [Get a cross-section](#get-a-cross-section) |
| `GET` | `/lahars/{job_id}/files/{name}` | [Download a lahar file](#download-a-lahar-file) |
| `GET` | `/lahars/{job_id}/combined/{simulation_id}` | [Combine a lahar with a simulation](#combine-a-lahar-with-a-simulation) |
| `GET` | `/lahars/{job_id}/combined/{simulation_id}/files/{name}` | [Download a combined map](#download-a-combined-map) |
| `POST` | `/lahars/{job_id}/cancel` | [Cancel a lahar](#cancel-a-lahar) |
| `POST` | `/lahars/{job_id}/duplicate` | [Run a lahar again](#run-a-lahar-again) |
| `DELETE` | `/lahars/{job_id}` | [Delete a lahar](#delete-a-lahar) |

**[System](#system)**

| Method | Path | Action |
|---|---|---|
| `GET` | `/capabilities` | [Get the capabilities](#get-the-capabilities) |
| `GET` | `/system` | [Get the system status](#get-the-system-status) |
| `POST` | `/system/caches/clear` | [Clear the caches](#clear-the-caches) |

**Data**

| Topic | Sections |
|---|---|
| [Scenario fields](#scenario-fields) | [scenario](#scenario), [piles](#piles), [flux_sources](#flux_sources), [domain](#domain), [material](#material), [measurements](#measurements), [numerics](#numerics), [request examples](#request-examples) |
| [Lahar fields](#lahar-fields) | [lahar](#lahar), [energy_cone](#energy_cone), [source](#source), [uncertainty](#uncertainty) |
| [Response objects](#response-objects) | [DEM](#dem-object), [simulation](#simulation-object), [lahar](#lahar-object), [progress](#progress), [grid](#grid), [decode grids](#decode-grids) |

## Connect

| | |
|---|---|
| Start the service | `uv run titan3d api serve` from `backend/`, or `uv run titan3d serve` with the web app |
| Base URL | `http://<host>:8000/api/v1`. Paths in the contents above follow this |
| Token | `Authorization: Bearer <token>`. Required unless the server runs with `APP_ENV=local`; `TITAN3D_API_AUTH` (`none` or `token`) overrides this. The two health paths stay open. Create a token with [`titan3d token create`](CLI-Reference.md#titan3d-token-create) |
| Password | HTTP Basic Auth, for people who use the web page: also accepted when `TITAN3D_BASIC_AUTH_USER` and `TITAN3D_BASIC_AUTH_PASSWORD` are set |
| Allowed host names | `APP_TRUSTED_HOSTS` must contain the host name that the client uses |
| Browsers | `APP_CORS_ORIGIN` must contain the origin of the web page. Not needed for calls from a backend |
| Request body | JSON, or `multipart/form-data` for files |
| Compression | Send `Accept-Encoding: gzip`. Results and previews are **always** gzip-compressed |

**Call Titan3D from the Signals backend, not from the browser.** Then the token stays on the server. For HTTPS and a proxy, see [deployment](../deploy/README.md#external-api-access).

Conventions in all requests and responses:

- Positions are longitude and latitude in degrees (WGS 84). Lengths are in metres, except the `domain` in kilometres. Time is in seconds.
- Directions are degrees clockwise from north.
- Dates are ISO 8601 in UTC.
- Unknown fields in a scenario or lahar are an error, not ignored.
- Old API addresses without a version, such as `/api/health`, and unsupported versions return 404. The API version is separate from the version of Titan3D.

## Typical workflow

1. [Check readiness](#check-readiness).
2. [Upload a DEM](#upload-a-dem) once and wait until it is `ready`. Keep its `id`.
3. [Estimate](#estimate-a-scenario) the scenario with `preflight=true` and show any error to the user.
4. [Submit](#submit-a-simulation) it with your own [`external_ref`](#safe-retries) and keep the `id`.
5. [Get the simulation](#get-a-simulation) every 1 to 2 seconds until it has ended. For a map meanwhile, [get the newest state](#get-the-map-of-one-state).
6. [Download](#download-a-file) the files, or [get the result grids](#get-the-result-grids) for a map.

```python
import os
import time

import httpx

api = httpx.Client(
    base_url="http://127.0.0.1:8000/api/v1",
    headers={"Authorization": f"Bearer {os.environ['TITAN3D_TOKEN']}"},
    timeout=60,
)

def check(response):
    if response.is_error:
        raise RuntimeError(f"{response.status_code}: {response.text}")
    return response

# 1. Terrain, once
with open("colima.tif", "rb") as file:
    dem = check(api.post("/dems", data={"name": "Colima 5 m"}, files={"files": file})).json()
while dem["status"] == "processing":
    time.sleep(1)
    dem = check(api.get(f"/dems/{dem['id']}")).json()
if dem["status"] == "failed":
    raise RuntimeError(dem["error"])

# 2. Scenario: everything left out gets its default
scenario = {
    "name": "Colima dome collapse",
    "dem_id": dem["id"],
    "piles": [{"lon": -103.618576, "lat": 19.511147, "height": 30, "radius": 55}],
    "domain": {"west_km": 1.6, "east_km": 0.6, "south_km": 1.6, "north_km": 0.6},
    "material": {"phi_bed_deg": 27, "phi_int_deg": 37},
    "numerics": {"dx": 10},
    "t_end": 30,
}
check(api.post("/scenarios/estimate", params={"preflight": True}, json=scenario))

# 3. Run
# after a lost answer, send it again with the same external_ref
job = check(api.post("/simulations", json=scenario, params={"external_ref": "my-run-1"})).json()["id"]
while (run := check(api.get(f"/simulations/{job}")).json())["status"] in ("queued", "running"):
    print(f"{run['progress']['fraction']:.0%}")
    time.sleep(2)
if run["status"] != "completed":
    raise RuntimeError(f"{run['status']}: {run['error']}")

# 4. Results
with open("max_depth.tif", "wb") as file:
    file.write(check(api.get(f"/simulations/{job}/files/max_depth.tif")).content)
```

## Errors

Errors have a JSON body with `detail`, in one of two forms. The only exception is a host name that is not allowed: that is plain text.

**A text**, for a wrong state or a scenario that does not fit the DEM:

```json
{
  "detail": "99.9% of the domain has no elevation data (west, east, north, south side). Shrink the extents or use a DEM that covers the area."
}
```

**A list**, for invalid fields. `loc` is the path to the field and `msg` the reason:

```json
{
  "detail": [
    {
      "type": "greater_than",
      "loc": ["body", "t_end"],
      "msg": "Input should be greater than 0",
      "input": -5,
      "ctx": {"gt": 0.0}
    }
  ]
}
```

For a combination that is not allowed, `loc` is only `["body"]`, `msg` starts with `Value error, `, and `input` repeats what you sent:

```jsonc
{
  "detail": [
    {
      "type": "value_error",
      "loc": ["body"],
      "msg": "Value error, Titan2D uses hydrostatic earth pressure with Voellmy and Pouliquen–Forterre friction",
      "input": {"name": "Colima dome collapse" /* … */},
      "ctx": {"error": {}}
    }
  ]
}
```

| Status | Meaning | What to do |
|---|---|---|
| 400 | Wrong kind of file, or host name not allowed (plain text) | Correct the request, or `APP_TRUSTED_HOSTS` |
| 401 | Token or password missing, wrong, expired or revoked | [Renew the token](#renew-your-token) in time, or create a new one on the server |
| 404 | This DEM, simulation, lahar, file or path does not exist | Check the `id` |
| 409 | Not possible in the current state | Wait, or delete what still uses it |
| 413 | Upload too large | Use fewer or smaller files |
| 422 | Invalid input | Show `detail` to the user |
| 502 | The example terrain could not be downloaded | Try again later |
| 503 | Service not ready | Try again later |

## Health

Cheap checks for monitoring. They never need a password.

### Check the service

```http
GET /api/v1/health
```

Tells whether the service is up, and its version.

**Request:** no parameters.

**Request example**

```bash
curl http://127.0.0.1:8000/api/v1/health
```

**Response `200`**

```json
{"status": "ok", "api_version": "v1", "version": "1.3.0", "commit": "unknown", "max_concurrent_runs": 1}
```

| Field | Type | Description |
|---|---|---|
| `status` | string | Always `ok` |
| `api_version` | string | Major version of this API |
| `version` | string | Titan3D version |
| `commit` | string | Git commit of the server |
| `max_concurrent_runs` | integer | How many simulations run at the same time |

### Check readiness

```http
GET /api/v1/health/ready
```

Tells whether the service can accept and start simulations: its database and its queue work. Use this one before submitting.

**Request:** no parameters.

**Request example**

```bash
curl -i http://127.0.0.1:8000/api/v1/health/ready
```

**Response `200`**

```json
{"status": "ready", "api_version": "v1"}
```

**Response `503`**: just after the start, or when the database or queue has a problem

```json
{"status": "not_ready", "api_version": "v1"}
```

## Queue

How busy the service is.

### Get the queue status

```http
GET /api/v1/queue
```

Counts of all simulations on the server, and free capacity.

**Request:** no parameters.

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/queue
```

**Response `200`**

```json
{
  "status": "normal",
  "queued": 1,
  "running": 1,
  "completed": 0,
  "failed": 0,
  "cancelled": 0,
  "interrupted": 0,
  "failed_or_interrupted_24h": 0,
  "worker_slots": 1,
  "active_workers": 1,
  "available_slots": 0,
  "dispatcher_ready": true
}
```

| Field | Type | Description |
|---|---|---|
| `status` | `normal` / `warning` / `critical` | `critical`: the queue does not work. `warning`: a run failed or was interrupted in the last 24 hours. Otherwise `normal`, also when busy |
| `queued` | integer | Waiting |
| `running` | integer | Calculating now |
| `completed` | integer | Finished |
| `failed` | integer | Stopped by an error |
| `cancelled` | integer | Cancelled by a user |
| `interrupted` | integer | Stopped because the server stopped |
| `failed_or_interrupted_24h` | integer | Failed or interrupted in the last 24 hours |
| `worker_slots` | integer | How many simulations can run at the same time |
| `active_workers` | integer | Slots in use |
| `available_slots` | integer | Free slots |
| `dispatcher_ready` | boolean | Whether the queue starts new runs |

**Errors**

| Status | When |
|---|---|
| 503 | The database cannot be read |

## Token

Your access token has an end date, by default 90 days after it was made. Renew it before then from your own program; nobody has to sign in.

1. Once a day, [check](#check-your-token) `expires_at`.
2. When less than 30 days are left, [renew](#renew-your-token) the token.
3. Store the new token, then use it.

Once a token has expired, only an administrator can help, with [`titan3d token create`](CLI-Reference.md#titan3d-token-create).

### Check your token

```http
GET /api/v1/token
```

Name and dates of the token you send.

**Request:** no parameters.

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/token
```

**Response `200`**

```json
{"name": "signals", "created_at": "2026-12-24T16:09:16+00:00", "expires_at": "2027-03-24T16:09:16+00:00"}
```

| Field | Type | Description |
|---|---|---|
| `name` | string | Name given when the token was created |
| `created_at` | string | Created, UTC |
| `expires_at` | string | The token works until this time, UTC |

**Errors**

| Status | When |
|---|---|
| 401 | The request has no valid token. A password is not enough here |

### Renew your token

```http
POST /api/v1/token/refresh
```

Makes a new token with the same name and lifetime. Your old token keeps working until the new one is **first used**, and 24 hours longer. So if the answer is lost, or you could not store it, ask again with the old token; the token you did not receive is cancelled.

**Request:** no parameters.

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:8000/api/v1/token/refresh
```

**Response `200`**

```json
{
  "name": "signals",
  "created_at": "2026-12-24T16:12:53+00:00",
  "expires_at": "2027-03-24T16:12:53+00:00",
  "token": "titan3d_…"
}
```

`token` is the new token. Titan3D stores only a hash, so it cannot show it again. The other fields are as in [Check your token](#check-your-token).

**Errors**

| Status | When |
|---|---|
| 401 | The request has no valid token |
| 409 | The token was already replaced, and the replacement is in use |

## DEMs

Terrain that simulations run on. Upload a DEM once, then use its `id` as `dem_id` in every scenario. The [DEM object](#dem-object) describes the fields of the responses.

### List DEMs

```http
GET /api/v1/dems
```

All DEMs on the server, newest first.

**Request:** no parameters.

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/dems
```

**Response `200`**

```json
[
  {
    "id": "dem-56c866fad8",
    "name": "Colima 5 m",
    "source": "upload",
    "status": "ready",
    "files": ["colima.tif"],
    "info": {
      "crs": "EPSG:32613",
      "bounds": [643000.0, 2156000.0, 645900.0, 2158900.0],
      "bounds_lonlat": [-103.637362, 19.49328, -103.60951, 19.51969],
      "res": [5.0, 5.0],
      "res_m": 5.0,
      "shape": [580, 580],
      "nan_fraction": 0.0,
      "summit": [-103.616508, 19.511696, 3870.94],
      "zmin": 2412.08,
      "sha256": "5b61fa767a30dca6335ef29ed66b24228d13a3c5eb98eab55a3cc6f3614c5ff5",
      "tiles": 1,
      "crs_assumed": false,
      "material": null
    },
    "error": null,
    "created_at": "2026-12-24T00:40:17+00:00",
    "updated_at": "2026-12-24T00:40:17+00:00",
    "jobs": 0,
    "material_jobs": 0
  }
]
```

### Upload a DEM

```http
POST /api/v1/dems
```

Stores one or more GeoTIFF tiles and joins them into one DEM in the background. The response arrives before that is finished: [get the DEM](#get-a-dem) every second until `status` is `ready` or `failed`.

**Request:** `multipart/form-data`

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `files` | form | file, repeatable | **required** | GeoTIFF tiles (`.tif` or `.tiff`). By default at most 64 files of 1,024 MB each |
| `name` | form | string | `""` | Display name, at most 80 characters. Empty: the first file name |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/dems \
  -F "name=Colima 5 m" -F "files=@colima.tif"
```

**Response `202`**

```json
{
  "id": "dem-56c866fad8",
  "name": "Colima 5 m",
  "source": "upload",
  "status": "processing",
  "files": ["colima.tif"],
  "info": null,
  "error": null,
  "created_at": "2026-12-24T00:40:17+00:00",
  "updated_at": "2026-12-24T00:40:17+00:00",
  "jobs": 0,
  "material_jobs": 0
}
```

**Errors**

| Status | When |
|---|---|
| 400 | A file is not a GeoTIFF: `{"detail": "'a.txt' is not a .tif/.tiff file."}` |
| 413 | Too many files, or a file is too large |
| 422 | `files` is missing |

A tile that cannot be used does not fail this request. The DEM then gets `status: "failed"` and a reason in `error`.

### Get a DEM

```http
GET /api/v1/dems/{dem_id}
```

One DEM with its status.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `dem_id` | path | string | **required** | `id` of the DEM |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/dems/dem-56c866fad8
```

**Response `200`**

```json
{
  "id": "dem-56c866fad8",
  "name": "Colima 5 m",
  "source": "upload",
  "status": "ready",
  "files": ["colima.tif"],
  "info": {
    "crs": "EPSG:32613",
    "bounds": [643000.0, 2156000.0, 645900.0, 2158900.0],
    "bounds_lonlat": [-103.637362, 19.49328, -103.60951, 19.51969],
    "res": [5.0, 5.0],
    "res_m": 5.0,
    "shape": [580, 580],
    "nan_fraction": 0.0,
    "summit": [-103.616508, 19.511696, 3870.94],
    "zmin": 2412.08,
    "sha256": "5b61fa767a30dca6335ef29ed66b24228d13a3c5eb98eab55a3cc6f3614c5ff5",
    "tiles": 1,
    "crs_assumed": false,
    "material": null
  },
  "error": null,
  "created_at": "2026-12-24T00:40:17+00:00",
  "updated_at": "2026-12-24T00:40:17+00:00",
  "jobs": 0,
  "material_jobs": 0
}
```

**Errors**

| Status | When |
|---|---|
| 404 | `{"detail": "DEM 'semeru' not found."}` |

### Delete a DEM

```http
DELETE /api/v1/dems/{dem_id}
```

Deletes a DEM and its files. Delete the simulations and lahars that use it first.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `dem_id` | path | string | **required** | `id` of the DEM |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X DELETE http://127.0.0.1:8000/api/v1/dems/dem-56c866fad8
```

**Response `204`**: no body.

**Errors**

| Status | When |
|---|---|
| 404 | The DEM does not exist |
| 409 | Simulations or lahars use this DEM, or it is still being processed: `{"detail": "Simulations or lahars use this DEM; delete them first."}` |

### Get a terrain preview

```http
GET /api/v1/dems/{dem_id}/preview
```

A reduced terrain grid of the whole DEM, for drawing a map and placing sources. See [Decode grids](#decode-grids).

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `dem_id` | path | string | **required** | `id` of the DEM |
| `max_cells` | query | integer, 64–1024 | `512` | Most cells per side |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" --compressed "http://127.0.0.1:8000/api/v1/dems/dem-56c866fad8/preview?max_cells=64"
```

**Response `200`**: encoded grids shortened. This DEM has a material map

```json
{
  "meta": {
    "dem_id": "dem-56c866fad8",
    "name": "Colima 5 m",
    "bounds_lonlat": [-103.637362, 19.49328, -103.60951, 19.51969],
    "res_m": 5.0,
    "summit": {"lon": -103.616508, "lat": 19.511696, "z": 3870.94, "x": 645172.5, "y": 2158032.5},
    "nx": 64,
    "ny": 63,
    "dx": 46.039631,
    "x0": 642999.99,
    "y0": 2155999.77,
    "crs": "EPSG:32613",
    "zmin": 2423.92,
    "zmax": 3865.95,
    "grid_bounds_lonlat": [-103.637583, 19.493281, -103.609288, 19.519273]
  },
  "terrain": "eJzF2fVbk28XAHCs…",
  "classes": "eJzt1jEOgCAQRFEY…",
  "valid": "eJyr/w8G/+pH6RFB…"
}
```

| Field | Description |
|---|---|
| `meta.nx`, `ny`, `dx` | Cells per side and cell size [m] |
| `meta.x0`, `y0` | Centre of the south-west cell, in metres of `meta.crs` |
| `meta.summit` | Highest point, in degrees and in `meta.crs` |
| `terrain` | Elevation, 16-bit |
| `valid` | One bit per cell: 1 where the DEM has data |
| `classes` | Surface class per cell, 8-bit, 0 for none. Only when the DEM has a material map |

**Errors**

| Status | When |
|---|---|
| 404 | The DEM does not exist |
| 409 | The DEM is not ready |

### Set the material map

```http
PUT /api/v1/dems/{dem_id}/material
```

Adds or replaces the map of surface classes that [`material.bed_classes`](#materialbed_classes) refers to. See the [material map guide](Material-Map.md).

**Request:** `multipart/form-data`

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `dem_id` | path | string | **required** | `id` of the DEM |
| `file` | form | file | **required** | One GeoTIFF with whole numbers from 1 to 100 |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X PUT -F "file=@classes.tif" \
  http://127.0.0.1:8000/api/v1/dems/dem-56c866fad8/material
```

**Response `200`**: the [DEM object](#dem-object), now with `info.material`:

```json
{
  "material": {
    "filename": "classes.tif",
    "shares": {"1": 0.082283, "2": 0.145907, "3": 0.77181},
    "unclassified": 0.0,
    "sha256": "9a818fec1ecc60059027e6edbcac06fab2ed65b76aa5ed43afaec0736b92dbd7"
  }
}
```

**Errors**

| Status | When |
|---|---|
| 400 | The file is not a `.tif` or `.tiff` |
| 404 | The DEM does not exist |
| 409 | The DEM is not ready, or simulations use its current map |
| 413 | The file is too large |
| 422 | The file cannot be read, or does not fit the DEM |

### Remove the material map

```http
DELETE /api/v1/dems/{dem_id}/material
```

Removes the map from the DEM.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `dem_id` | path | string | **required** | `id` of the DEM |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X DELETE http://127.0.0.1:8000/api/v1/dems/dem-56c866fad8/material
```

**Response `200`**: the [DEM object](#dem-object), with `info.material: null`.

**Errors**

| Status | When |
|---|---|
| 404 | The DEM does not exist or has no map: `{"detail": "This DEM has no material map."}` |
| 409 | Simulations use this map |

### Add the Colima example

```http
POST /api/v1/dems/examples/colima
```

Adds a ready DEM of Colima with a made-up material map, for testing. The server downloads the files (about 3 MB) from GitHub the first time. Later calls return the same DEM.

**Request:** no parameters.

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:8000/api/v1/dems/examples/colima
```

**Response `200`**: the [DEM object](#dem-object), with `status: "ready"`.

**Errors**

| Status | When |
|---|---|
| 502 | The download failed |

## Scenarios

Helpers for preparing a scenario. They start nothing and save nothing. All fields are in [Scenario fields](#scenario-fields).

### Get the default scenario

```http
GET /api/v1/scenarios/default
```

A complete scenario with every field at its default: a summit collapse at Semeru. Its `dem_id` is only a placeholder, so replace it with the `id` of a DEM on the server.

**Request:** no parameters.

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/scenarios/default
```

**Response `200`**

```json
{
  "schema_version": 1,
  "model": "single-phase",
  "name": "Semeru summit collapse",
  "dem_id": "semeru",
  "piles": [
    {
      "lon": 112.9225,
      "lat": -8.108,
      "height": 60.0,
      "radius": 300.0,
      "radius_minor": null,
      "orientation_deg": 0.0,
      "shape": "paraboloid",
      "speed": 0.0,
      "direction_deg": 0.0,
      "solid_fraction": null
    }
  ],
  "flux_sources": [],
  "domain": {"center_lon": null, "center_lat": null, "west_km": 6.0, "east_km": 16.0, "south_km": 14.0, "north_km": 6.0},
  "material": {
    "rheology": "coulomb",
    "phi_bed_deg": 24.0,
    "phi_int_deg": 34.0,
    "bed_classes": [],
    "mu": 0.12,
    "xi": 1000.0,
    "pouliquen_forterre": {"phi1_deg": 32.9, "phi2_deg": 42.0, "phi3_deg": 33.9, "beta": 0.65, "length_m": 0.001, "depth_gradient": "titan2d"},
    "earth_pressure": "savage-hutter",
    "curvature": true,
    "stopping": "none",
    "two_phase": {
      "rho_s": 2700.0,
      "rho_f": 1200.0,
      "viscosity": 0.1,
      "diameter": 0.005,
      "gravity": 9.8,
      "reference_length_m": null,
      "reference_height_m": null
    }
  },
  "measurements": {"planes": [], "points": []},
  "numerics": {
    "engine": "titan2d-method",
    "dx": 20.0,
    "cfl": 0.4,
    "backend": "numba",
    "precision": "float64",
    "h_dry": 0.001,
    "amr": false,
    "amr_gradient": 0.05,
    "amr_buffer": 2,
    "amr_regrid_every": 4,
    "amr_coarsen_delay": 3,
    "length_scale_m": 4000.0,
    "height_scale_m": null,
    "order": "first",
    "cells_across_axis": 16
  },
  "t_end": 300.0,
  "output_every": 2.0
}
```

### Get the grid presets

```http
GET /api/v1/scenarios/presets
```

Suggested values for `numerics.dx`, in metres.

**Request:** no parameters.

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/scenarios/presets
```

**Response `200`**

```json
{"quick": 40.0, "standard": 20.0, "fine": 10.0}
```

### Estimate a scenario

```http
POST /api/v1/scenarios/estimate
```

Checks a scenario and returns its size, released volume and a rough run time. With `preflight=true` it also checks the DEM: status, coverage, and whether all sources lie inside the domain; and the server: the engine and the number of CPUs.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `preflight` | query | boolean | `false` | Also check against the DEM |
| body | body | [scenario](#scenario) | **required** | JSON |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d @scenario.json \
  "http://127.0.0.1:8000/api/v1/scenarios/estimate?preflight=true"
```

`scenario.json`: the example of [Submit a simulation](#submit-a-simulation).

**Response `200`**

```json
{
  "grid_shape": [220, 220],
  "cells": 48400,
  "memory_mb": 6.2,
  "released_m3": 285099.53,
  "frames": 31,
  "runtime_class": "seconds",
  "phase_released_m3": null
}
```

| Field | Type | Description |
|---|---|---|
| `grid_shape` | array of 2 integers | Rows and columns of the grid |
| `cells` | integer | Rows × columns |
| `memory_mb` | number | Approximate memory [MB] |
| `released_m3` | number | Volume that piles and vents release [m³], by formula |
| `frames` | integer | Number of saved states |
| `runtime_class` | `seconds` / `minutes` / `tens of minutes` / `hours` / `depends on native AMR` | Rough run time. `depends on native AMR` means unknown: the original engine |
| `phase_released_m3` | object of numbers or null | Two-phase flow only: volumes of `solid` and `fluid`; else null |

**Errors**

| Status | When |
|---|---|
| 404 | `preflight`: the DEM does not exist |
| 409 | `preflight`: the DEM is not ready |
| 422 | The scenario is invalid, or with `preflight` it does not fit the DEM, has too many cells or asks for too many CPUs |

### Export a scenario as YAML

```http
POST /api/v1/scenarios/export
```

Turns a scenario into a commented YAML file that the web app and the command line can load.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| body | body | [scenario](#scenario) | **required** | JSON |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d @scenario.json \
  -o scenario.yaml http://127.0.0.1:8000/api/v1/scenarios/export
```

**Response `200`**: `application/x-yaml`, shortened here

```yaml
# titan3d scenario configuration
# … a comment for every field …
schema_version: 1
model: single-phase
name: Colima dome collapse
dem_id: dem-56c866fad8
piles:
- lon: -103.618576
  lat: 19.511147
  height: 30.0
  radius: 55.0
  radius_minor: null
  orientation_deg: 0.0
  shape: cylinder
  speed: 0.0
  direction_deg: 0.0
# …
```

**Errors**

| Status | When |
|---|---|
| 422 | The scenario is invalid |

### Import a scenario from YAML

```http
POST /api/v1/scenarios/import
```

Reads a YAML file and returns it as a scenario. Mistakes in the file are listed in the response, which still has status `200`: check `ok`.

**Request:** `multipart/form-data`

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `file` | form | file | **required** | YAML in UTF-8, at most 256 KB |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -F "file=@scenario.yaml" \
  http://127.0.0.1:8000/api/v1/scenarios/import
```

**Response `200`**: a file with a mistake

```json
{
  "ok": false,
  "scenario": null,
  "errors": [{"loc": "material.phi_bed_deg", "msg": "Input should be less than 60"}]
}
```

For a valid file, `ok` is true, `errors` is empty and `scenario` holds the complete [scenario](#scenario).

**Errors**

| Status | When |
|---|---|
| 400 | The file is larger than 256 KB or not UTF-8 text |

## Simulations

Submit, follow and read runs. The [simulation object](#simulation-object) describes the fields of the responses.

A run goes from `queued` to `running` to `completed`. It can also end as `failed`, `cancelled`, or `interrupted` when the server stops.

### Submit a simulation

```http
POST /api/v1/simulations
```

Checks the scenario against its DEM and puts it in the queue. Fields you leave out get their [default](#scenario-fields). Unknown fields are rejected.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `external_ref` | query | string | | Your own ID of this run, 1–128 letters, digits, `.`, `_` or `-`. See [safe retries](#safe-retries) |
| body | body | [scenario](#scenario) | **required** | JSON |

**Request example** (`scenario.json`)

```json
{
  "name": "Colima dome collapse",
  "dem_id": "dem-56c866fad8",
  "piles": [{"lon": -103.618576, "lat": 19.511147, "height": 30, "radius": 55, "shape": "cylinder"}],
  "domain": {"west_km": 1.6, "east_km": 0.6, "south_km": 1.6, "north_km": 0.6},
  "material": {"rheology": "coulomb", "phi_bed_deg": 27, "phi_int_deg": 37},
  "measurements": {
    "planes": [
      {
        "name": "Upper ravine",
        "a": {"lon": -103.6215, "lat": 19.5095},
        "b": {"lon": -103.6195, "lat": 19.5075}
      }
    ],
    "points": [{"name": "Station A", "lon": -103.6205, "lat": 19.5098}]
  },
  "numerics": {"dx": 10},
  "t_end": 30,
  "output_every": 1
}
```

```bash
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d @scenario.json \
  "http://127.0.0.1:8000/api/v1/simulations?external_ref=signals-4711"
```

More request bodies: [Voellmy, Pouliquen–Forterre, vents, two-phase](#request-examples).

**Response `202`**

```json
{"id": "9dc24200b492", "status": "queued", "estimated_cells": 48400, "grid_shape": [220, 220]}
```

| Field | Type | Description |
|---|---|---|
| `id` | string | Use this in all other calls |
| `status` | `queued` / `running` / `completed` / `failed` / `cancelled` / `interrupted` | `queued` |
| `estimated_cells` | integer | Rows × columns |
| `grid_shape` | array of 2 integers | Rows and columns of the grid |

**Response `200`**: this `external_ref` was submitted before. The body describes the existing run, with its current `status`

**Errors**

| Status | When |
|---|---|
| 404 | The DEM does not exist |
| 409 | The DEM is not ready, or `external_ref` belongs to a different request |
| 422 | A field is invalid, a combination is not allowed, the domain is not covered by the DEM, a source lies outside the domain, the grid has too many cells, or the original engine is not installed. See [Errors](#errors) |

#### Safe retries

Give every run its own `external_ref`, for example its ID in your database. If the answer is lost, send the same request with the same
`external_ref` again: Titan3D starts the run once and returns it every time. A different scenario with a used `external_ref` gives `409`.
Deleting a run frees its `external_ref`.

[Lahars](#submit-a-lahar) work the same way, from version 1.2.1. Simulations and lahars share the IDs, so do not give a lahar the `external_ref` of its simulation.

**Without `external_ref`, sending the same request twice starts two runs.**

### List simulations

```http
GET /api/v1/simulations
```

One page of simulations, the most recent first. Each entry is a short version of the [simulation object](#simulation-object); [get the simulation](#get-a-simulation) for its scenario, provenance and files.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `status` | query | `queued` / `running` / `completed` / `failed` / `cancelled` / `interrupted` | all | Only these states. Repeat it for several: `status=queued&status=running` |
| `external_ref` | query | string | | Only the simulation with your own ID |
| `limit` | query | integer, 1–200 | `50` | Most simulations on one page |
| `offset` | query | integer, from 0 | `0` | How many simulations to skip |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" --compressed "http://127.0.0.1:8000/api/v1/simulations?limit=1"
```

**Response `200`**

```jsonc
{
  "items": [
    {
      "id": "64002c175b00",
      "name": "E2E titan2d",
      "dem_id": "dem-8a4ebadfec",
      "status": "completed",
      "model": "single-phase",
      "engine": "titan2d",
      "dx": 10.0,
      "t_end": 60.0,
      "grid_shape": [450, 450],
      "progress": {"fraction": 1.0, "sim_t": 60.0, "frames": 31, "hmax": 5.889555 /* … */},
      "parent_job_id": null,
      "external_ref": "signals-titan2d-1798128628",
      "created_at": "2026-12-24T16:10:29+00:00",
      "started_at": "2026-12-24T16:10:29+00:00",
      "finished_at": "2026-12-24T16:12:53+00:00",
      "error": null,
      "cancel_requested": false
    }
  ],
  "total": 3,
  "limit": 1,
  "offset": 0
}
```

| Field | Type | Description |
|---|---|---|
| `items` | array | Simulations on this page. `progress` is as in [progress](#progress), always without `phase` |
| `items[].model`, `engine`, `dx` | string, string, number | From the scenario. Null when an incompatible older version saved the run |
| `items[].grid_shape` | array of 2 integers or null | Rows and columns; null until the run starts |
| `total` | integer | Simulations that match the filters, on all pages |
| `limit`, `offset` | integer | As requested |

A new run moves the others down, so the same one can appear on two pages. Recognise runs by `id`.

**Errors**

| Status | When |
|---|---|
| 422 | `limit` or `offset` is out of range, or `status` is unknown |

### Get a simulation

```http
GET /api/v1/simulations/{job_id}
```

Status, progress and available files. Poll this every 1 to 2 seconds while the status is `queued` or `running`.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the simulation |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" --compressed http://127.0.0.1:8000/api/v1/simulations/9dc24200b492
```

**Response `200`**: another run, in progress (`scenario` and `provenance` shortened)

```jsonc
{
  "id": "742a39019114",
  "name": "Slow run",
  "dem_id": "dem-56c866fad8",
  "status": "running",
  "scenario": {"name": "Slow run", "dem_id": "dem-56c866fad8" /* … */},
  "progress": {
    "fraction": 0.133333,
    "sim_t": 4.0,
    "t_end": 30.0,
    "steps": 222,
    "frames": 5,
    "elapsed_s": 2.270118,
    "eta_s": 14.755766,
    "hmax": 14.991952,
    "umax": 30.697113,
    "runout": 164.368634,
    "area": 0.049969,
    "vol_in_domain": 1.0,
    "vol_out": 0.0,
    "released_m3": 284953.12,
    "phase": null
  },
  "provenance": {
    "titan3d_version": "1.0.0",
    "git_commit": "2bf0d66",
    "dem_sha256": "5b61fa767a30dca6335ef29ed66b24228d13a3c5eb98eab55a3cc6f3614c5ff5",
    "engine": "titan2d-method" /* … */
  },
  "grid": {
    "nx": 880,
    "ny": 880,
    "dx": 2.5,
    "x0": 643356.25,
    "y0": 2156371.25,
    "crs": "EPSG:32613",
    "bounds": [643355.0, 2156370.0, 645555.0, 2158570.0],
    "bounds_lonlat": [-103.633952, 19.496807, -103.612823, 19.516524],
    "zmin": 2591.62,
    "zmax": 3870.79
  },
  "parent_job_id": null,
  "external_ref": null,
  "created_at": "2026-12-24T00:40:18+00:00",
  "started_at": "2026-12-24T00:40:18+00:00",
  "finished_at": null,
  "error": null,
  "cancel_requested": false,
  "artifacts": ["run.log"]
}
```

When finished, `status` is `completed`, `progress.fraction` is 1 and `artifacts` lists the files:

```json
{
  "status": "completed",
  "finished_at": "2026-12-24T00:40:31+00:00",
  "error": null,
  "artifacts": [
    "max_depth.tif",
    "max_speed.tif",
    "measurements.csv",
    "inundation.geojson",
    "inundation.kml",
    "scenario.yaml",
    "summary.json",
    "run.log"
  ]
}
```

**Errors**

| Status | When |
|---|---|
| 404 | `{"detail": "Simulation '…' not found."}` |
| 422 | The run was saved by an incompatible older version |

### Get the statistics over time

```http
GET /api/v1/simulations/{job_id}/frames
```

One entry per saved state so far. Works while the run is still going, for live charts.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the simulation |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" --compressed http://127.0.0.1:8000/api/v1/simulations/9dc24200b492/frames
```

**Response `200`**

```jsonc
[
  {
    "t": 0.0,
    "steps": 0,
    "vol": 1.0,
    "vol_out": 0.0,
    "released_m3": 285000.0,
    "hmax": 30.0,
    "umax": 0.0,
    "area": 0.012,
    "runout": 61.9,
    "phase": null
  },
  {
    "t": 1.0,
    "steps": 12,
    "vol": 1.0,
    "vol_out": 0.0,
    "released_m3": 285000.0,
    "hmax": 28.81,
    "umax": 11.64,
    "area": 0.0235,
    "runout": 92.2,
    "phase": null
  }
  // one entry per saved state
]
```

| Field | Type | Description |
|---|---|---|
| `t` | number | Simulated time [s] |
| `steps` | integer | Calculation steps so far |
| `vol` | number | Volume inside the domain, as a fraction of `released_m3` |
| `vol_out` | number or null | Fraction that left the domain. Null with the original engine |
| `released_m3` | number | Volume released so far [m³] |
| `hmax` | number | Greatest depth at this time [m] |
| `umax` | number | Highest speed at this time [m/s] |
| `area` | number | Area deeper than 0.1 m at this time [km²] |
| `runout` | number | Greatest distance of the flow from the first source [m] |
| `phase` | object of numbers or null | Two-phase flow only: figures for solid and fluid; else null |

**Errors**

| Status | When |
|---|---|
| 404 | The simulation does not exist |

### Get the map of one state

```http
GET /api/v1/simulations/{job_id}/frames/{k}/map
```

One saved state, for a map that follows a run. It works in every status, so you can also show how far a failed, cancelled or interrupted run came.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the simulation |
| `k` | path | integer, from 0 | **required** | Saved state. The newest is `progress.frames` − 1 |
| `max_cells` | query | integer, 128–1600 | `640` | Most cells per side. Larger grids are thinned out |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" --compressed -o state.json \
  http://127.0.0.1:8000/api/v1/simulations/742a39019114/frames/4/map
```

**Response `200`**: the format of the [result grids](#get-the-result-grids) with one state, so the same code can draw both. `meta` has only these fields:

| Field | Description |
|---|---|
| `meta.frame`, `meta.t` | The state `k` and its simulated time [s] |
| `meta.partial` | Always true. `/result` does not have this field |
| `meta.model` | Flow model |
| `meta.nx`, `ny`, `dx`, `stride`, `x0`, `y0`, `crs`, `nframes`, `zmin`, `zmax`, `hmax`, `vmax` | As in the result grids; `nframes` is 1 |

`hmax` and `vmax` are the largest values of **this state**. Decode with them, but draw all states with one fixed colour scale: otherwise the same colour means another depth in every state. `hmaxField` is the depth of this state, not the greatest depth so far.

A saved state never changes, so keep it instead of asking again.

**Errors**

| Status | When |
|---|---|
| 404 | The simulation does not exist, state `k` is not saved yet, or the run was stopped in version 1.0.1 or older |

### Get the result grids

```http
GET /api/v1/simulations/{job_id}/result
```

Everything needed to draw and play the result: terrain, depth and speed of every saved state, and greatest depth. Values are reduced to 8 bits for display. For measurements and GIS, use the [files](#download-a-file).

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the simulation |
| `max_cells` | query | integer, 128–1600 | `640` | Most cells per side. Larger grids are thinned out |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" --compressed -o result.json \
  "http://127.0.0.1:8000/api/v1/simulations/9dc24200b492/result?max_cells=640"
```

**Response `200`**: example with `max_cells=128`, shortened. `meta` has more fields, and `measurements` starts at 0 s

```jsonc
{
  "meta": {
    "title": "Colima dome collapse",
    "model": "single-phase",
    "rheology": "coulomb",
    "every": 1.0,
    "t_end": 30.0,
    "volume_m3": 285000.0,
    "sources": [
      {
        "kind": "pile",
        "x": 644956.0,
        "y": 2157970.03,
        "height": 30.0,
        "radius": 55.0,
        "shape": "cylinder",
        "radius_minor": null,
        "orientation_deg": 0.0,
        "speed": 0.0,
        "direction_deg": 0.0,
        "lon": -103.618576,
        "lat": 19.511147,
        "solid_fraction": null
      }
    ],
    "measurements": {
      "basis": "saved states",
      "t": [
        9.0,
        10.0
        // …
      ],
      "planes": [
        {
          "name": "Upper ravine",
          "a": [644650.6, 2157785.27],
          "b": [644862.28, 2157565.6],
          "rate_m3_s": [
            6.343,
            531.064
            // …
          ],
          "volume_m3": [
            3.2,
            271.9
            // …
          ],
          "peak_rate_m3_s": 12426.56,
          "total_m3": 122022.9
        }
      ],
      "points": [
        {
          "name": "Station A",
          "x": 644755.28,
          "y": 2157819.32,
          "depth_m": [
            2.4814,
            3.5577
            // …
          ],
          "speed_m_s": [
            30.324,
            29.79
            // …
          ],
          "max_depth_m": 4.6517,
          "max_speed_m_s": 30.324,
          "arrival_s": 8.0
        }
      ]
    },
    "nx": 110,
    "ny": 110,
    "dx": 20.0,
    "stride": 2,
    "x0": 643370.0,
    "y0": 2156380.0,
    "crs": "EPSG:32613",
    "nframes": 31,
    "zmin": 2596.88,
    "zmax": 3869.08,
    "hmax": 30.3592,
    "vmax": 50.24852
  },
  "stats": [
    {
      "t": 0.0,
      "steps": 0,
      "vol": 1.0,
      "vol_out": 0.0,
      "released_m3": 285000.0,
      "hmax": 30.0,
      "umax": 0.0,
      "area": 0.012,
      "runout": 61.9
    }
    // as in the statistics over time
  ],
  "terrain": "eJwUVwVQVN/bVhSU…",
  "depth": "eJzsvXmwLFle3/du…",
  "speed": "eJzs3WeUXPd5Jvj+…",
  "hmaxField": "eJztmdtv2/YVx2vr…"
}
```

| Field | Description |
|---|---|
| `meta.nx`, `ny`, `dx` | Cells per side and cell size [m] of these grids |
| `meta.stride` | 2 means every second cell of the calculation |
| `meta.x0`, `y0` | Centre of the south-west cell, in metres of `meta.crs` |
| `meta.nframes`, `every` | Number of saved states and seconds between them |
| `meta.hmax`, `vmax`, `zmin`, `zmax` | Scales for [decoding](#decode-grids) |
| `meta.measurements` | Results of [measurements](#measurements), or null |
| `stats` | [Statistics over time](#get-the-statistics-over-time) |
| `terrain` | Elevation, 16-bit |
| `depth`, `speed` | All saved states one after another, 8-bit |
| `hmaxField` | Greatest depth during the run, 8-bit |
| `phase_fields` | Two-phase flow only: `solid_depth`, `fluid_depth`, `solid_speed`, `fluid_speed` and `solid_fraction`, with their scales in `meta.phase_scales` |

**Errors**

| Status | When |
|---|---|
| 404 | The simulation does not exist |
| 409 | The run is not completed: `{"detail": "Simulation is running; results exist only when completed."}` |

### Download a file

```http
GET /api/v1/simulations/{job_id}/files/{name}
```

Full-resolution results and records of a run. `artifacts` in the [simulation object](#simulation-object) lists the files that exist.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the simulation |
| `name` | path | string | **required** | One of the names below |

| Name | Content | Available |
|---|---|---|
| `max_depth.tif` | Greatest depth [m], GeoTIFF | always |
| `max_speed.tif` | Highest speed [m/s], GeoTIFF | always |
| `inundation.geojson` | Outline of the area deeper than 0.1 m, longitude and latitude | always |
| `inundation.kml` | The same outline for Google Earth | always |
| `summary.json` | Key figures of the run | always |
| `scenario.yaml` | The scenario | always |
| `run.log` | Log | always, also for failed runs |
| `measurements.csv` | Discharge, volume, depth and speed over time | with [measurements](#measurements) |
| `max_solid_depth.tif`, `max_fluid_depth.tif`, `max_solid_speed.tif`, `max_fluid_speed.tif` | Maxima per phase | two-phase flow |
| `final_solid_fraction.tif` | Solid share at the end [%] | two-phase flow |
| `native-input.py`, `native.log`, `native-manifest.json` | Input, log and versions of the original Titan2D | engine `titan2d` |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -o max_depth.tif \
  http://127.0.0.1:8000/api/v1/simulations/9dc24200b492/files/max_depth.tif
```

**Response `200`**: the file. Example of `summary.json` (shortened):

```json
{
  "frames": 31,
  "steps": 506,
  "wall_time_s": 2.590041,
  "hmax": 30.359199,
  "umax": 50.26646,
  "runout": 1274.75,
  "inundated_km2": 0.9437,
  "vol_in_domain": 1.0,
  "vol_out": 0.0,
  "released_m3": 285000.0
}
```

`inundated_km2` is the area that was covered at any time. `area` in the statistics is the area at one time.

Example of `measurements.csv`:

```text
time_s,rate_m3_s Upper ravine,volume_m3 Upper ravine,depth_m Station A,speed_m_s Station A
9.0,6.343,3.2,2.4814,30.324
10.0,531.064,271.9,3.5577,29.79
11.0,3260.764,2167.8,4.1216,29.075
```

**Errors**

| Status | When |
|---|---|
| 404 | The simulation does not exist, or this file does not exist for it |
| 422 | `name` is not in the list |

### Cancel a simulation

```http
POST /api/v1/simulations/{job_id}/cancel
```

Cancels a waiting run at once, or asks a running one to stop. Get the simulation until its status is `cancelled`. A finished run stays as it is.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the simulation |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:8000/api/v1/simulations/9dc24200b492/cancel
```

**Response `200`**: the [simulation object](#simulation-object). A running simulation first shows `cancel_requested: true` and still `status: "running"`:

```json
{"id": "742a39019114", "status": "running", "cancel_requested": true}
```

**Errors**

| Status | When |
|---|---|
| 404 | The simulation does not exist |

### Run a simulation again

```http
POST /api/v1/simulations/{job_id}/duplicate
```

Queues a new run with the same scenario.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the simulation to repeat |
| `external_ref` | query | string | | Your own ID of the new run, 1–128 letters, digits, `.`, `_` or `-`. See [safe retries](#safe-retries) |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:8000/api/v1/simulations/9dc24200b492/duplicate
```

**Response `202`**: the new simulation. Its `parent_job_id` is the old `id`

```json
{"id": "e97ab6176365", "status": "queued", "estimated_cells": 48400, "grid_shape": [220, 220]}
```

**Response `200`**: this `external_ref` was used before for the same request. The body describes that run

**Errors**

| Status | When |
|---|---|
| 404 | The simulation or its DEM does not exist |
| 409 | The DEM is not ready, or `external_ref` belongs to a different request |
| 422 | This version no longer supports the settings of that run |

### Delete a simulation

```http
DELETE /api/v1/simulations/{job_id}
```

Deletes a run with all its files. A waiting or running simulation is stopped first. This cannot be undone.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the simulation |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X DELETE http://127.0.0.1:8000/api/v1/simulations/9dc24200b492
```

**Response `204`**: no body.

**Errors**

| Status | When |
|---|---|
| 404 | The simulation does not exist |

## Lahars

Areas that lahars can cover, after LaharZ; see [the method and its limits](Laharz.md). A lahar needs a DEM and no simulation, but the deposit of one can [feed it](#source). The result is an area for each volume: **it has no depth, speed or arrival time, and it is not an official hazard map.**

Lahars wait in the same [queue](#queue) as simulations, but they are separate: the `id` of a lahar gives 404 under `/simulations`, and the reverse.

### Preview a lahar

```http
POST /api/v1/lahars/preview
```

Shows the streams, the zone inside the energy cone and the starting points before you run a lahar. The first preview of an area takes the longest: about 7 seconds for 8 million cells and 25 seconds for 25 million on a 20-thread CPU. The server keeps the streams of the last three areas, so another cone, stream threshold or point takes 1 to 4 seconds. It calculates one preview at a time.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| body | body | [lahar](#lahar) | **required** | JSON. Leave out `energy_cone` and `points` to see only the streams; then set `domain.center_lon` and `domain.center_lat` |
| `max_cells` | query | integer, 128–1600 | `640` | Most cells per side. Larger grids are thinned out |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" --compressed -d @lahar.json \
  http://127.0.0.1:8000/api/v1/lahars/preview
```

**Response `200`**: encoded grids and lists shortened

```jsonc
{
  "meta": {
    "dem_id": "dem-48ebb20b44",
    "name": "Colima lahar",
    "grid": {"nx": 560, "ny": 560, "dx": 5.0 /* … */},
    "stream_threshold_km2": 0.025,
    "energy_cone": {"hl": 0.6, "area_km2": 3.7891, "apex_lon": -103.6165084, "apex_lat": 19.5116956},
    "points": [
      {
        "name": "1",
        "lon": -103.6293022,
        "lat": 19.5143229,
        "x": 643827.5,
        "y": 2158312.5,
        "elevation_m": 3045.3,
        "upstream_km2": 0.0798,
        "on_stream": true,
        "moved_m": 0.0
      }
    ],
    "problem": null,
    "warnings": ["The energy cone reaches the edge of the area, so starting points may be missing. …"],
    "stride": 1,
    "nx": 560,
    "ny": 560,
    "dx": 5.0 /* x0, y0, crs, zmin and zmax, as in the terrain preview */
  },
  "terrain": "eJzF2fVbk28XAHCs…",
  "flows": [],
  "streams": "eJzt1jEOgCAQRFEY…",
  "proximal": "eJyr/w8G/+pH6RFB…"
}
```

| Field | Description |
|---|---|
| `meta.grid` | [Grid](#grid) of the calculation. `meta.nx`, `ny` and `dx` describe the display grids, which can be coarser |
| `meta.stream_threshold_km2` | `stream_threshold` as an area. It depends on the cell size |
| `meta.energy_cone` | H/L, area and apex of the cone, or null |
| `meta.source` | With a [source](#source): its settings and the figures below, else null |
| `meta.source.title`, `dem`, `time_s` | Name of the simulation, name of its DEM, and the time of the state that is used [s] |
| `meta.source.solids_only`, `moving` | Whether a two-phase flow leaves its fluid out, and the share of the volume that was still faster than 0.1 m/s |
| `meta.source.deposit_m3`, `deposit_in_area_m3`, `deposit_upstream_m3` | Volume of the deposit, the part inside the area, and the part that drains through the starting points [m³] |
| `meta.points[]` | Starting points. `moved_m` is the distance to the place you gave. With a source, `deposit_m3` is the deposit that drains through the point |
| `meta.problem` | Why these settings cannot run and what to change, or null. `points` is then empty |
| `meta.warnings` | What to know before you use the zones |
| `terrain` | Elevation, 16-bit; see [Decode grids](#decode-grids) |
| `streams`, `proximal` | 8-bit, 1 on a stream or inside the energy cone. `proximal` is null without a cone |
| `flows` | Always empty here; see [Get the zones](#get-the-zones) |

**Errors**

| Status | When |
|---|---|
| 404 | The DEM or the simulation of `source` does not exist |
| 409 | The DEM is not ready, or the simulation is not completed |
| 422 | As for [Submit a lahar](#submit-a-lahar), a point lies in the sea or on the edge of the area, or the deposit lies outside the area |
| 503 | Another preview took longer than a minute. Try again |

### Read starting points from a file

```http
POST /api/v1/lahars/points
```

Reads a GeoPackage, GeoJSON or CSV file and returns its points in longitude and latitude, ready for `points` of a [lahar](#lahar). The server does not keep the file.

- **GeoPackage:** point layers in any coordinate system.
- **GeoJSON:** points and multipoints, in longitude and latitude unless the file names another coordinate system.
- **CSV:** the first line names the columns, separated by commas, semicolons or tabs. Use `lon` and `lat` (also `longitude` and `latitude`, `bujur` and `lintang`) for degrees in WGS 84. Use `x` and `y` (also `easting` and `northing`) for other coordinates, and send `epsg` with them.

A column or property called `name`, `nama`, `label`, `title`, `point` or `id` names the points. Repeated names get a number, and names longer than 60 characters are shortened.

**Request:** `multipart/form-data`

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `file` | form | file | **required** | At most 10 MB and 50 points |
| `epsg` | form | integer, 1–999999 | | EPSG code of a file that does not name its coordinate system |
| `layer` | form | string | | Layer of a GeoPackage with several point layers |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -F "file=@points.csv" -F "epsg=32749" \
  http://127.0.0.1:8000/api/v1/lahars/points
```

**Response `200`**

```json
{
  "points": [{"name": "Kobokan", "lon": 112.9342611, "lat": -8.1189402}],
  "needs": null,
  "layer": null,
  "layers": [],
  "skipped": 0
}
```

If `needs` is `"layer"` or `"epsg"`, `points` is empty: send the file again with that parameter. `layers` lists the point layers of a GeoPackage as `{"name": …, "features": …}`. `skipped` counts features without a point, such as lines.

**Errors**

| Status | When |
|---|---|
| 413 | The file is larger than 10 MB |
| 422 | The file is damaged, has no points or has more than 50, or `epsg` or `layer` is unknown |

### Export a lahar as YAML

```http
POST /api/v1/lahars/export
```

Returns the settings as a commented YAML file, which the Lahar tab and [`titan3d lahar run`](CLI-Reference.md) can load.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| body | body | [lahar](#lahar) | **required** | JSON |

**Response `200`**: `application/x-yaml`

### Import a lahar from YAML

```http
POST /api/v1/lahars/import
```

Reads a YAML file, such as the `lahar.yaml` of a run, and returns it as a lahar. Mistakes in the file are listed in the response, which still has status `200`: check `ok`. The file may name a DEM or simulation that this server does not have; choose another one before you submit it.

**Request:** `multipart/form-data`

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `file` | form | file | **required** | YAML in UTF-8, at most 256 KB |

**Response `200`**: a file with a mistake

```json
{
  "ok": false,
  "lahar": null,
  "errors": [{"loc": "energy_cone.hl", "msg": "Input should be greater than 0"}]
}
```

For a valid file, `ok` is true, `errors` is empty and `lahar` holds the complete [lahar](#lahar).

**Errors**

| Status | When |
|---|---|
| 400 | The file is larger than 256 KB or not UTF-8 text |

### Submit a lahar

```http
POST /api/v1/lahars
```

Checks the settings against the DEM and puts the lahar in the queue. Fields you leave out get their [default](#lahar-fields). Unknown fields are rejected.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `external_ref` | query | string | | Your own ID of this lahar, 1–128 letters, digits, `.`, `_` or `-`. See [safe retries](#safe-retries). New in 1.2.1 |
| body | body | [lahar](#lahar) | **required** | JSON |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d @lahar.json \
  "http://127.0.0.1:8000/api/v1/lahars?external_ref=signals-4712"
```

`lahar.json`:

```json
{
  "name": "Colima lahar",
  "dem_id": "dem-48ebb20b44",
  "domain": {"center_lon": -103.62344, "center_lat": 19.50649, "west_km": 1.4, "east_km": 1.4, "south_km": 1.4, "north_km": 1.4},
  "energy_cone": {"lon": -103.616508, "lat": 19.511696, "hl": 0.6},
  "volumes_m3": [1000, 10000]
}
```

**Response `202`**

```json
{"id": "3c60dbb839c6", "status": "queued", "dx": 5.0, "grid_shape": [560, 560], "estimated_cells": 313600}
```

**Response `200`**: this `external_ref` was submitted before. The body describes the existing lahar, with its current `status`

**Errors**

| Status | When |
|---|---|
| 404 | The DEM or the simulation of `source` does not exist |
| 409 | The DEM is not ready, the simulation is not completed, or `external_ref` belongs to a different request |
| 422 | A field is invalid, the files of the simulation cannot be used, the DEM does not cover the area, the apex or a point lies outside it, or the grid has more cells than `limits.max_lahar_cells` in the [capabilities](#get-the-capabilities) |

### List lahars

```http
GET /api/v1/lahars
```

One page of lahars, the most recent first. Each entry is a short version of the [lahar object](#lahar-object).

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `status` | query | `queued` / `running` / `completed` / `failed` / `cancelled` / `interrupted` | all | Only these states. Repeat it for several |
| `external_ref` | query | string | | Only the lahar with your own ID |
| `limit` | query | integer, 1–200 | `50` | Most lahars on one page |
| `offset` | query | integer, from 0 | `0` | How many lahars to skip |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" --compressed "http://127.0.0.1:8000/api/v1/lahars?limit=1"
```

**Response `200`**

```jsonc
{
  "items": [
    {
      "id": "3c60dbb839c6",
      "name": "Colima lahar",
      "dem_id": "dem-48ebb20b44",
      "status": "completed",
      "progress": {"fraction": 1.0, "elapsed_s": 18.922, "eta_s": 0.0},
      "flow_type": "lahar",
      "volumes_m3": [1000.0, 10000.0],
      "dx": 5.0,
      "grid_shape": [560, 560] /* … */
    }
  ],
  "total": 1,
  "limit": 1,
  "offset": 0
}
```

`flow_type` and `volumes_m3` are null when an incompatible version saved the lahar. With a [source](#source), `volumes_m3` is empty, and `fractions` and `simulation_id` are set; without one, both are null. `dx` and `grid_shape` are null until it starts.

**Errors**

| Status | When |
|---|---|
| 422 | `limit` or `offset` is out of range, or `status` is unknown |

### Get a lahar

```http
GET /api/v1/lahars/{job_id}
```

Status, progress, settings and available files. Poll this every 1 to 2 seconds while the status is `queued` or `running`.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the lahar |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" --compressed http://127.0.0.1:8000/api/v1/lahars/3c60dbb839c6
```

**Response `200`**: the [lahar object](#lahar-object)

**Errors**

| Status | When |
|---|---|
| 404 | The lahar does not exist |
| 422 | The lahar was saved by an incompatible version |

### Get the zones

```http
GET /api/v1/lahars/{job_id}/result
```

Everything needed to draw the zones in a browser. For GIS, use the [files](#download-a-lahar-file).

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the lahar |
| `max_cells` | query | integer, 128–1600 | `640` | Most cells per side. Larger grids are thinned out |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" --compressed -o zones.json "http://127.0.0.1:8000/api/v1/lahars/3c60dbb839c6/result"
```

**Response `200`**: the grids of the [preview](#preview-a-lahar), and:

| Field | Description |
|---|---|
| `meta` | All of `summary.json`, and the size of the display grids |
| `meta.flows[]` | One entry for each point and volume. With a [source](#source), `fraction` is the share of the deposit |
| `meta.volumes[]` | Area that all lahars of one volume cover together. With a source, there is one entry for each `fraction`, and `volume_m3` is the sum of its lahars |
| `meta.sections` | `true` when the lahar has [cross-sections](#get-a-cross-section). Missing in lahars that a version before 1.3.0 calculated |
| `meta.uncertainty` | With [uncertainty](#uncertainty): the samples, the factors of error, the area of each volume with a chance of at least 5, 50 and 95%, and for each entry of `meta.flows` the share of its samples that the edge of the terrain cut off. Else null |
| `flows[]` | The cells of each entry of `meta.flows`, in the same order: 32-bit whole numbers, compressed as in [Decode grids](#decode-grids). Cell `k` is in row `k // nx`, from the south, and column `k % nx` |
| `chance[]` | With uncertainty: one 8-bit grid for each entry of `meta.volumes`, with the largest chance in each display cell in whole percent, rounded down, but at least 1 where any sample came. Else null |

**Errors**

| Status | When |
|---|---|
| 404 | The lahar does not exist |
| 409 | The lahar is not completed |

### Get a cross-section

```http
GET /api/v1/lahars/{job_id}/section
```

Returns the valley at one cell of a lahar's channel: the ground along the three lines that LaharZ fills there, and how far each volume fills them. **The level only sets the width of the zone. It is not a forecast of the flow depth.**

Give either a place or a distance along the channel. A place moves to the nearest channel cell. Where channels have joined, the section belongs to the nearest starting point upstream; `points` lists all of them.

The first request for a lahar takes about 2 seconds on a large grid, and later ones less than 0.1 seconds. The server keeps only the last lahar in memory.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `point` | query | string | | Name of a starting point. Needed with `distance_km`; with a place, the default is any point |
| `lon`, `lat` | query | number | | A place |
| `distance_km` | query | number ≥ 0 | | Distance along the channel from `point` |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/v1/lahars/1542b81d5ae1/section?lon=112.95&lat=-8.15"
```

**Response `200`**: lists shortened

```jsonc
{
  "point": "42",
  "points": ["42"],
  "distance_km": 3.214,
  "length_km": 17.92,
  "lon": 112.9500312,
  "lat": -8.1499127,
  "x": 714861.2,
  "y": 9098549.9,
  "elevation_m": 1043.55,
  "moved_m": 12.4,
  "lines": [
    {
      "name": "west-east",
      "across": true,
      "spacing_m": 8.3,
      "ends": [[714761.6, 9098549.9], [714960.8, 9098549.9]],
      "distance_m": [-99.6, -91.3 /* … */],
      "elevation_m": [1071.2, 1068.9 /* … */],
      "levels": [
        {
          "status": "filled",
          "level_m": 1052.55,
          "from_m": -20.75,
          "to_m": 12.45,
          "width_m": 33.2,
          "area_m2": 118.6,
          "limit_m2": 107.7,
          "volume_m3": 100000.0,
          "fraction": null
        }
      ]
    }
  ],
  "note": "The level is the one that LaharZ uses to find the width of the zone. …"
}
```

- `lines`: the one across the channel first. With `diagonal: laharz`, no line lies across a channel that runs diagonally, because the original fills the one along it instead. `ends` are in the CRS of the `grid`, and `distance_m` counts from the channel, negative to the left end.
- `status`: `filled` reached the limit `c1 V^(2/3)`; `edge`: the terrain ended first; `area`: the lahar had covered all its area; `before`: it ended upstream, and its numbers are null.

**Errors**

| Status | When |
|---|---|
| 404 | The lahar does not exist |
| 409 | The lahar is not completed, or a version before 1.3.0 calculated it: run it again |
| 422 | No lahar starts at `point`, or the request has not exactly one of a place and a distance |

### Download a lahar file

```http
GET /api/v1/lahars/{job_id}/files/{name}
```

Full-resolution results and records. `artifacts` in the [lahar object](#lahar-object) lists the files that exist.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the lahar |
| `name` | path | string | **required** | One of the names below |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -o zones.tif http://127.0.0.1:8000/api/v1/lahars/3c60dbb839c6/files/zones.tif
```

| Name | Content |
|---|---|
| `zones.tif` | Smallest volume [m³] that covers each cell, or with a [source](#source) the smallest share of the deposit [%]; 0 for none |
| `zones.geojson` | One outline for each point and volume, with its area, length and reason to stop |
| `zones.kml` | The same zones, the starting points and the energy cone for Google Earth |
| `points.geojson` | Starting points with elevation and upstream area |
| `proximal_zone.geojson` | Zone inside the energy cone. Only when the lahar has a cone |
| `streams.tif` | 1 on a stream |
| `probability.tif` | Chance that a lahar covers the cell [%], one band per volume. Only with [uncertainty](#uncertainty) |
| `probability.geojson` | Outlines of a chance of at least 5, 50 and 95% for each volume. Only with uncertainty |
| `summary.json` | Settings, areas, one entry for each lahar, and warnings |
| `lahar.yaml` | The settings, for [`titan3d lahar run`](CLI-Reference.md#titan3d-lahar-run) |
| `run.log` | Log, also for failed runs |

**Response `200`**: the file. One entry of `flows` in `summary.json`:

```json
{
  "point": "1",
  "volume_m3": 1000.0,
  "area_km2": 0.0062,
  "area_limit_km2": 0.02,
  "section_limit_m2": 5.0,
  "length_km": 0.97,
  "stop": "edge",
  "cut_sections": 0,
  "complete": false
}
```

`complete` is false when the edge of the terrain cuts the zone off. The real zone is then larger.

**Errors**

| Status | When |
|---|---|
| 404 | The lahar does not exist, or it has no such file |
| 422 | `name` is not in the list |

### Combine a lahar with a simulation

```http
GET /api/v1/lahars/{job_id}/combined/{simulation_id}
```

Shows a completed lahar and a completed simulation on one map, with the areas that only the flow, only the lahar and both cover. The simulation need not feed the lahar, and it can use another DEM, but its flow must reach the area of the lahar. The flow covers a cell where its largest depth is more than 0.1 m; the lahar covers a cell that any of its zones reaches.

**The two areas come from different methods.** Read them side by side, not as one hazard zone. A small overlap is normal: lahars start where streams leave the energy cone or the flow, so `flow_only` does not mean that a place is safe from lahars.

The first request for a pair takes the longest: about 5 seconds for 13 million cells. The server keeps the map until you [clear the caches](#clear-the-caches). If the simulation feeds the lahar, the map still works after you delete the simulation.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the lahar |
| `simulation_id` | path | string | **required** | `id` of the simulation |
| `max_cells` | query | integer, 128–1600 | `640` | Most cells per side. Larger grids are thinned out |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" --compressed "http://127.0.0.1:8000/api/v1/lahars/3c60dbb839c6/combined/7f5416a51f5b"
```

**Response `200`**

```json
{
  "meta": {
    "lahar": {"id": "3c60dbb839c6", "title": "Semeru link", "dem": "Semeru"},
    "simulation": {"id": "7f5416a51f5b", "title": "Semeru collapse", "dem": "Semeru", "time_s": 600.0},
    "feeds_lahar": true,
    "threshold_m": 0.1,
    "areas": {"flow_only_km2": 12.7917, "lahar_only_km2": 7.9397, "both_km2": 0.0176},
    "areas_by_size": [
      {"fraction": 0.1, "flow_only_km2": 12.8023, "lahar_only_km2": 3.0251, "both_km2": 0.007}
    ],
    "warnings": [],
    "note": "The areas come from different methods. …",
    "nx": 605,
    "ny": 605,
    "stride": 6,
    "hmax": 60.14
  },
  "depth": "eJzt…",
  "classes": "eJzt…"
}
```

| Field | Description |
|---|---|
| `meta.feeds_lahar` | Whether the deposit of this simulation feeds the lahar |
| `meta.areas` | Areas [km²] for all lahars together |
| `meta.areas_by_size[]` | The same for the lahars of one `volume_m3`, or of one `fraction` when a [source](#source) feeds them |
| `meta.hmax` | Largest depth of the flow in this area [m] |
| `depth` | Largest depth of the flow during the simulation, 8-bit: `hmax × (value / 255)²` |
| `classes` | 8-bit: 0 none, 1 flow only, 2 lahar only, 3 both. A thinned cell shows the highest class in it, so measure areas in the files, not here |

With the same `max_cells`, both grids have the cells of [the zones](#get-the-zones), which also have the terrain. See [Decode grids](#decode-grids).

**Errors**

| Status | When |
|---|---|
| 404 | The lahar or the simulation does not exist |
| 409 | The lahar or the simulation is not completed |
| 422 | The flow did not reach the area of the lahar, or the files of the simulation cannot be used |

### Download a combined map

```http
GET /api/v1/lahars/{job_id}/combined/{simulation_id}/files/{name}
```

The [combined map](#combine-a-lahar-with-a-simulation) at full resolution. The server makes the files on the first request.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the lahar |
| `simulation_id` | path | string | **required** | `id` of the simulation |
| `name` | path | string | **required** | One of the names below |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -o combined.tif http://127.0.0.1:8000/api/v1/lahars/3c60dbb839c6/combined/7f5416a51f5b/files/combined.tif
```

| Name | Content |
|---|---|
| `combined.tif` | Three bands on the grid of the lahar: class (1 flow only, 2 lahar only, 3 both), largest depth of the flow [m], and the band of `zones.tif`; 0 for none |
| `combined.geojson` | One outline for each class, with its area |
| `combined.kml` | The same outlines for Google Earth |
| `combined.json` | `meta` of the combined map, without the display grids |

**Response `200`**: the file

**Errors**: as for [Combine a lahar with a simulation](#combine-a-lahar-with-a-simulation); also 422 when `name` is not in the list

### Cancel a lahar

```http
POST /api/v1/lahars/{job_id}/cancel
```

Cancels a waiting lahar at once, or asks a running one to stop. A running lahar finishes its search for streams first, which can take up to a minute. A finished lahar stays as it is.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the lahar |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:8000/api/v1/lahars/3c60dbb839c6/cancel
```

**Response `200`**: the [lahar object](#lahar-object)

**Errors**

| Status | When |
|---|---|
| 404 | The lahar does not exist |

### Run a lahar again

```http
POST /api/v1/lahars/{job_id}/duplicate
```

Queues a new lahar with the same settings.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the lahar |
| `external_ref` | query | string | | Your own ID of the new lahar. See [safe retries](#safe-retries) |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:8000/api/v1/lahars/3c60dbb839c6/duplicate
```

**Response `202`**: as for [Submit a lahar](#submit-a-lahar). The `parent_job_id` of the new lahar is the old `id`

**Response `200`**: this `external_ref` was used before for the same request. The body describes that lahar

**Errors**

| Status | When |
|---|---|
| 404 | The lahar or its DEM does not exist |
| 409 | The DEM is not ready, or `external_ref` belongs to a different request |
| 422 | This version no longer supports the settings of that lahar |

### Delete a lahar

```http
DELETE /api/v1/lahars/{job_id}
```

Deletes a lahar with all its files. A waiting or running one is stopped first. This cannot be undone.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `job_id` | path | string | **required** | `id` of the lahar |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X DELETE http://127.0.0.1:8000/api/v1/lahars/3c60dbb839c6
```

**Response `204`**: no body.

**Errors**

| Status | When |
|---|---|
| 404 | The lahar does not exist |

## System

For administrators. In a shared installation, block these two paths for other users (see [deployment](../deploy/README.md#external-api-access)).

### Get the capabilities

```http
GET /api/v1/capabilities
```

Tells which engines can run now, how many CPUs one run may use, and the largest run. Read it when a setup form opens: offer only the available
engines, limit `numerics.n_jobs` to `cpu.limit`, and warn when the grid exceeds `limits.max_cells`. It is fast, because the Docker check is reused for 15 seconds.

**Request:** no parameters.

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/capabilities
```

**Response `200`**

```json
{
  "cpu": {"total": 20, "limit": 18, "default": 18},
  "engines": [
    {"key": "titan2d-method", "name": "Titan3D", "available": true, "reason": null},
    {
      "key": "titan2d",
      "name": "Original Titan2D 4.2.0",
      "available": false,
      "reason": "Docker is not running; start it or run `titan3d titan2d setup`"
    }
  ],
  "limits": {"max_cells": 5000000, "max_lahar_cells": 25000000, "max_run_hours": 6.0}
}
```

| Field | Type | Description |
|---|---|---|
| `cpu.total` | integer | CPUs of the server |
| `cpu.limit` | integer | Largest value for `numerics.n_jobs`: two CPUs stay free |
| `cpu.default` | integer | CPUs that the Titan3D engine uses when `n_jobs` is null |
| `engines[].key` | string | Value for `numerics.engine` |
| `engines[].name` | string | Name to show |
| `engines[].available` | boolean | Whether the engine can run now |
| `engines[].reason` | string or null | What is missing when it cannot |
| `limits.max_cells` | integer | Most grid cells (rows × columns). Larger grids get `422`. Set with `TITAN3D_MAX_CELLS` |
| `limits.max_lahar_cells` | integer | The same limit for [lahars](#lahars), which need less work per cell. Set with `TITAN3D_MAX_LAHAR_CELLS` |
| `limits.max_run_hours` | number | After this time a run is stopped and ends as `failed`; waiting in the queue does not count. 0 means no limit. Set with `TITAN3D_MAX_RUN_HOURS` |

### Get the system status

```http
GET /api/v1/system
```

Disk, memory, CPU, services, storage, and whether the original Titan2D engine is ready.

| Parameter | In | Type | Default | Description |
|---|---|---|---|---|
| `refresh` | query | boolean | `false` | Measure now. Otherwise a reading of up to 5 minutes old is used |

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" --compressed "http://127.0.0.1:8000/api/v1/system?refresh=true"
```

**Response `200`**: shortened; host details are made up

```jsonc
{
  "condition": "warning",
  "measured_at": "2026-12-24T00:40:33+00:00",
  "cache_seconds": 300,
  "host": "titan3d-server",
  "os": "Ubuntu 24.04",
  "environment": "Production · API only",
  "python": "3.12.7",
  "titan3d": "1.0.0",
  "commit": "2bf0d66",
  "output_dir": "/srv/titan3d/output",
  "data_dir": "/srv/titan3d/output",
  "app_env": "production",
  "app_debug": false,
  "server_uptime_s": 1002307.09,
  "app_uptime_s": 19.391189,
  "resources": [
    {
      "key": "memory",
      "label": "Memory",
      "detail": "Physical RAM, excluding reclaimable cache",
      "fraction": 0.480512,
      "used": "16.3 GB",
      "capacity": "34.0 GB",
      "free": "17.6 GB",
      "status": "normal",
      "thresholds": {"warning": 0.8, "critical": 0.9}
    }
    // also disk and cpu
  ],
  "services": [
    {
      "key": "sqlite",
      "name": "SQLite",
      "version": "v3.45.3",
      "status": "normal",
      "response_ms": 2.17,
      "details": [{"label": "Database", "value": "titan3d.db"}],
      "note": null
    }
    // also queue, numba and others
  ],
  "titan2d": [
    {"key": "docker", "name": "Docker", "ok": true, "detail": "Installed", "fix": null}
    // also engine, image and toolchain
  ],
  "storage": [
    {
      "key": "runs",
      "label": "Run outputs",
      "description": "Frames, GeoTIFFs, outlines, configs and logs per run",
      "files": 52,
      "bytes": 2119354,
      "size": "2.1 MB",
      "regenerable": false
    }
    // more categories
  ],
  "notes": ["…"]
}
```

| Field | Description |
|---|---|
| `condition` | Worst status of all: `normal`, `warning` or `critical` |
| `resources[]` | `fraction` is the used share. `thresholds` are the shares at which `status` changes |
| `services[]` | State of each service. `native_titan2d` is `normal` when the original engine can run |
| `titan2d[]` | What the original engine needs. `ok`: true, false, or null when it could not be checked. `fix` says what to do |
| `storage[]` | Data on disk. `regenerable` data can be cleared |
| `data_dir` | Same as `output_dir` |

### Clear the caches

```http
POST /api/v1/system/caches/clear
```

Deletes terrain previews, streams found for lahar previews, combined maps, and result grids. They are made again when needed. Runs and DEMs are not affected.

**Request:** no parameters.

**Request example**

```bash
curl -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:8000/api/v1/system/caches/clear
```

**Response `200`**

```json
{"files": 2, "bytes": 416684, "size": "416.7 kB"}
```

## Scenario fields

The body of [Submit a simulation](#submit-a-simulation), and `scenario` in responses. Only `dem_id` has no useful default. If you leave out both `piles` and `flux_sources`, one default pile at Semeru is used, so always send your own source.

### Scenario

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `schema_version` | integer | `1` | — | Version of this format |
| `model` | `single-phase` / `pitman-le` | `"single-phase"` | — | `single-phase`: dry grains. `pitman-le`: solid and fluid |
| `name` | string | `"Semeru summit collapse"` | 1–120 characters | Label of the run |
| `dem_id` | string | `"semeru"` | 1–64 characters | `id` of a DEM on the server. The default is a placeholder |
| `piles` | array of [piles](#piles) | one default pile | — | Material released at 0 s |
| `flux_sources` | array of [vents](#flux_sources) | `[]` | — | Vents that release material over time |
| `domain` | [domain](#domain) | all defaults | — | Area to calculate |
| `material` | [material](#material) | all defaults | — | Friction |
| `measurements` | [measurements](#measurements) | all defaults | — | Discharge lines and points |
| `numerics` | [numerics](#numerics) | all defaults | — | Grid and engine |
| `t_end` | number | `300.0` | > 0, ≤ 86,400 | Simulated time [s] |
| `output_every` | number | `2.0` | > 0, ≤ 3,600 | Output interval [s] |

- `piles` and `flux_sources` together: 1 to 32 sources.
- `output_every` must not exceed `t_end`, and `t_end / output_every` must be at most 2,000.

### piles

Volume: ½ π · `radius` · `radius_minor` · `height` for a paraboloid, twice that for a cylinder.

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `lon` | number | `112.9225` | ≥ -180, ≤ 180 | Longitude [deg] |
| `lat` | number | `-8.108` | ≥ -90, ≤ 90 | Latitude [deg] |
| `height` | number | `60.0` | > 0, ≤ 1,000 | Peak thickness H [m] |
| `radius` | number | `300.0` | > 0, ≤ 10,000 | Radius R [m] |
| `radius_minor` | number or null | `null` | > 0, ≤ 10,000 | Radius across the orientation axis [m]; null makes the footprint circular |
| `orientation_deg` | number | `0.0` | ≥ 0, < 360 | Direction of the radius axis, clockwise from north [deg] |
| `shape` | `paraboloid` / `cylinder` | `"paraboloid"` | — | Form of the pile |
| `speed` | number | `0.0` | ≥ 0, ≤ 200 | Initial speed [m/s] |
| `direction_deg` | number | `0.0` | ≥ 0, < 360 | Initial direction, clockwise from north [deg] |
| `solid_fraction` | number or null | `null` | ≥ 0, < 1 | Solid share of the volume. Required with `pitman-le`; ignored otherwise |

### flux_sources

Volume: ¼ π · `radius` · `radius_minor` · `influx` · `duration` with `linear-decay`, twice that with `constant`.

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `lon` | number | `112.9225` | ≥ -180, ≤ 180 | Longitude [deg] |
| `lat` | number | `-8.108` | ≥ -90, ≤ 90 | Latitude [deg] |
| `radius` | number | `100.0` | > 0, ≤ 5,000 | Footprint radius [m] |
| `radius_minor` | number or null | `null` | > 0, ≤ 5,000 | Radius across the orientation axis [m]; null makes the footprint circular |
| `orientation_deg` | number | `0.0` | ≥ 0, < 360 | Direction of the radius axis, clockwise from north [deg] |
| `influx` | number | `1.0` | > 0, ≤ 50 | Extrusion rate at the centre when the vent opens [m/s] |
| `start` | number | `0.0` | ≥ 0 | Start time [s] |
| `duration` | number | `60.0` | > 0 | Duration [s] |
| `profile` | `linear-decay` / `constant` | `"linear-decay"` | — | `linear-decay` falls to zero, as in Titan2D. `constant` needs engine `titan2d-method` |
| `speed` | number | `0.0` | ≥ 0, ≤ 200 | Initial speed [m/s] |
| `direction_deg` | number | `0.0` | ≥ 0, < 360 | Initial direction, clockwise from north [deg] |
| `solid_fraction` | number or null | `null` | ≥ 0, < 1 | Solid share of the volume. Required with `pitman-le`; ignored otherwise |

### domain

A rectangle around an anchor point. The DEM must cover it. Set both `center_lon` and `center_lat`, or neither.

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `center_lon` | number or null | `null` | ≥ -180, ≤ 180 | Anchor longitude; defaults to the first source |
| `center_lat` | number or null | `null` | ≥ -90, ≤ 90 | Anchor latitude; defaults to the first source |
| `west_km` | number | `6.0` | > 0, ≤ 100 | Extent west of anchor [km] |
| `east_km` | number | `16.0` | > 0, ≤ 100 | Extent east of anchor [km] |
| `south_km` | number | `14.0` | > 0, ≤ 100 | Extent south [km] |
| `north_km` | number | `6.0` | > 0, ≤ 100 | Extent north [km] |

### material

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `rheology` | `coulomb` / `voellmy` / `pouliquen-forterre` | `"coulomb"` | — | Friction law |
| `phi_bed_deg` | number | `24.0` | > 0, < 60 | Coulomb and two-phase: bed friction angle [°] |
| `phi_int_deg` | number | `34.0` | > 0, < 60 | Coulomb and two-phase: internal friction angle [°], at least `phi_bed_deg` |
| `bed_classes` | array of [bed classes](#materialbed_classes) | `[]` | at most 100 | Bed friction per class of the DEM's material map. Empty: the map is not used |
| `mu` | number | `0.12` | > 0, < 1 | Voellmy: friction coefficient μ |
| `xi` | number | `1000.0` | > 0, ≤ 10,000 | Voellmy: turbulence coefficient ξ [m/s²] |
| `pouliquen_forterre` | [Pouliquen–Forterre](#materialpouliquen_forterre) | all defaults | — | Used with `rheology: pouliquen-forterre` |
| `earth_pressure` | `hydrostatic` / `savage-hutter` | `"savage-hutter"` | — | Depends on the friction law, see below |
| `curvature` | boolean | `true` | — | Extra friction in curved terrain. Must be true with engine `titan2d` |
| `stopping` | `none` / `drag-based` / `static-friction` | `"none"` | — | `drag-based`: Titan2D's rule. `static-friction`: also holds deposits at rest, only with engine `titan2d-method` |
| `two_phase` | [two-phase material](#materialtwo_phase) | all defaults | — | Used with `model: pitman-le` and engine `titan2d-method`. Leave it out with engine `titan2d` |

**`earth_pressure` must match the friction law:**

| `rheology` | `earth_pressure` | `numerics.order` | `stopping` |
|---|---|---|---|
| `coulomb` | `savage-hutter` | `first` or `second` | any |
| `coulomb`, with `model: pitman-le` | `savage-hutter` | `first` | `none` |
| `voellmy` | `hydrostatic` | `first`; `second` only with engine `titan2d-method` | any (drag-based is always on) |
| `pouliquen-forterre` | `hydrostatic` | `first`; `second` only with engine `titan2d-method` | `none` (it has its own rule) |

The default is `savage-hutter`, so always send `hydrostatic` with Voellmy and Pouliquen–Forterre.

### material.bed_classes

Only with single-phase flow and Coulomb friction. Each code may occur once and must exist in the DEM's [material map](#set-the-material-map). `phi_bed_deg` must not exceed `material.phi_int_deg`. All other ground uses `material.phi_bed_deg`.

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `code` | integer | **required** | ≥ 1, ≤ 100 | Number of the class in the map |
| `name` | string | `""` | 0–60 characters | Label, for display only |
| `phi_bed_deg` | number | **required** | > 0, < 60 | Basal friction angle [deg] |

### material.pouliquen_forterre

`phi1_deg` ≤ `phi3_deg` ≤ `phi2_deg`, and `phi1_deg` < `phi2_deg`.

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `phi1_deg` | number | `32.9` | > 0, < 60 | Friction angle φ1 [deg] |
| `phi2_deg` | number | `42.0` | > 0, < 60 | Friction angle φ2, larger than φ1 [deg] |
| `phi3_deg` | number | `33.9` | > 0, < 60 | Friction angle φ3 at rest, φ1 to φ2 [deg] |
| `beta` | number | `0.65` | > 0, ≤ 10 | Froude number above which the dynamic friction applies |
| `length_m` | number | `0.001` | > 0, ≤ 10 | Length scale L [m] |
| `depth_gradient` | `titan2d` / `corrected` | `"titan2d"` | — | `titan2d`: the push of the depth gradient counts twice, as in Titan2D. `corrected`: it counts once; engine `titan2d-method` only |

### material.two_phase

The original Titan2D has these defaults built in and rejects other values. `rho_f` must be less than `rho_s`. Set both reference scales, or neither.

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `rho_s` | number | `2700.0` | > 0 | Solid density [kg/m³] |
| `rho_f` | number | `1200.0` | > 0 | Fluid density [kg/m³] |
| `viscosity` | number | `0.1` | > 0 | Fluid dynamic viscosity in terminal-velocity closure [Pa s] |
| `diameter` | number | `0.005` | > 0 | Solid particle diameter [m] |
| `gravity` | number | `9.8` | > 0 | Gravitational acceleration [m/s²] |
| `reference_length_m` | number or null | `null` | > 0 | Titan2D compatibility length scale [m] |
| `reference_height_m` | number or null | `null` | > 0 | Titan2D compatibility height scale [m] |

### measurements

Single-phase flow only, with either engine. Names must be unique. Results are in `measurements.csv` and in `meta.measurements` of the [result grids](#get-the-result-grids). They come from the saved states, so a shorter `output_every` is more accurate. Discharge reads slightly low: 1 to 5% in our Colima tests at 10 m.

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `planes` | array of [discharge lines](#measurementsplanes) | `[]` | at most 20 | Lines that measure discharge |
| `points` | array of [measuring points](#measurementspoints) | `[]` | at most 50 | Points that record depth and speed |

### measurements.planes

`a` and `b` are objects with `lon` and `lat` in degrees.

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `name` | string | **required** | 1–60 characters | Label in the results |
| `a` | object with `lon`, `lat` | **required** | — | Start of the line |
| `b` | object with `lon`, `lat` | **required** | — | End of the line; flow to the right of A to B counts as positive |

### measurements.points

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `lon` | number | **required** | ≥ -180, ≤ 180 | Longitude [deg] |
| `lat` | number | **required** | ≥ -90, ≤ 90 | Latitude [deg] |
| `name` | string | **required** | 1–60 characters | Label in the results |

### numerics

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `engine` | `titan2d-method` / `titan2d` | `"titan2d-method"` | — | `titan2d-method`: Titan2D's calculation in Python. `titan2d`: the original Titan2D 4.2.0, which must be installed on the server |
| `dx` | number | `20.0` | ≥ 2.5, ≤ 500 | Grid spacing [m]; for the original Titan2D this is only the output raster spacing |
| `cfl` | number | `0.4` | > 0.05, ≤ 0.9 | Two-phase flow only: Courant number |
| `backend` | `numpy` / `numba` | `"numba"` | — | `numba` is much faster. Use `numpy` only for checks |
| `n_jobs` | integer or null | null | 1 up to all CPUs of the server but two | CPUs for this run. Null uses as many as allowed; the original Titan2D then uses the server setting, 4 by default. `422` above the limit. The limit is per run, so runs at the same time can use more together. Two-phase flow in the Titan3D engine uses several CPUs only with 2 to 8; `backend: numpy` ignores the value |
| `precision` | `float64` / `float32` | `"float64"` | — | Floating-point precision; float32 is for two-phase flow only |
| `h_dry` | number | `0.001` | > 0, ≤ 0.1 | Two-phase flow only: dry threshold [m] |
| `amr` | boolean | `false` | — | Adaptive mesh; dx is the finest cell. Single-phase flow uses Titan2D's own multilevel mesh and rules; two-phase flow has an experimental mesh with two cell sizes |
| `amr_gradient` | number | `0.05` | > 0, ≤ 1 | Two-phase flow only: relative depth/velocity variation triggering refinement |
| `amr_buffer` | integer | `2` | ≥ 1, ≤ 8 | Two-phase flow only: refinement buffer in parent cells |
| `amr_regrid_every` | integer | `4` | ≥ 1, ≤ 32 | Two-phase flow only: complete RK steps between mesh updates |
| `amr_coarsen_delay` | integer | `3` | ≥ 1, ≤ 16 | Two-phase flow only: quiet mesh updates required before coarsening |
| `length_scale_m` | number | `4000` | > 0 | Single-phase flow: Titan2D's length scale [m] |
| `height_scale_m` | number or null | `null` | > 0 | Single-phase flow: Titan2D's height scale [m]; null derives it from the released volume |
| `order` | `first` / `second` | `"first"` | — | Order of the single-phase calculation. Engine `titan2d` has `second` for Coulomb friction only |
| `cells_across_axis` | integer | `16` | ≥ 4, ≤ 128 | Original Titan2D only: mesh cells across the smallest pile or vent |

Fields marked "Two-phase flow only" must stay at their defaults in every other case. This includes two-phase flow with engine `titan2d`. The adaptive mesh (`amr`) needs `backend: numba`.

**Engine `titan2d` has extra limits:**

| Topic | Limit |
|---|---|
| Vents | `profile: linear-decay` only |
| Start | Something must be released at 0 s: a pile, or a vent with `start: 0` |
| Pile `speed` | Only with a single pile, and never with two-phase flow |
| `material.curvature` | Must be true |
| `material.stopping` | Not `static-friction` |
| `numerics.amr` | Must be false; it always uses its own adaptive mesh |
| Two-phase flow | Piles only, all with the same `solid_fraction`; leave `material.two_phase` out |
| DEM | North-up, square pixels, in the local UTM projection, and without gaps |
| Domain | Piles and vents must lie well inside it |

Two-phase flow needs `dx` of at least 10 m with engine `titan2d-method`, where it is experimental. Use engine `titan2d` for it.

### Request examples

Each is a complete body. Replace `dem_id` with a DEM that covers the location.

**Coulomb with a material map**

```json
{
  "name": "Bed friction by surface",
  "dem_id": "dem-56c866fad8",
  "piles": [{"lon": -103.618576, "lat": 19.511147, "height": 30, "radius": 55}],
  "domain": {"west_km": 1.6, "east_km": 0.6, "south_km": 1.6, "north_km": 0.6},
  "material": {
    "phi_bed_deg": 30,
    "phi_int_deg": 37,
    "bed_classes": [
      {"code": 1, "name": "Lava", "phi_bed_deg": 32},
      {"code": 3, "name": "Ravine deposits", "phi_bed_deg": 24}
    ]
  },
  "numerics": {"dx": 10},
  "t_end": 120
}
```

**Voellmy with a vent**

```json
{
  "name": "Dome extrusion",
  "dem_id": "dem-56c866fad8",
  "piles": [],
  "flux_sources": [{"lon": -103.618576, "lat": 19.511147, "radius": 55, "influx": 5, "duration": 20}],
  "domain": {"west_km": 1.6, "east_km": 0.6, "south_km": 1.6, "north_km": 0.6},
  "material": {"rheology": "voellmy", "mu": 0.2, "xi": 500, "earth_pressure": "hydrostatic"},
  "numerics": {"dx": 10},
  "t_end": 120
}
```

**Pouliquen–Forterre**

```json
{
  "name": "Pouliquen-Forterre",
  "dem_id": "dem-56c866fad8",
  "piles": [{"lon": -103.618576, "lat": 19.511147, "height": 30, "radius": 55}],
  "domain": {"west_km": 1.6, "east_km": 0.6, "south_km": 1.6, "north_km": 0.6},
  "material": {
    "rheology": "pouliquen-forterre",
    "earth_pressure": "hydrostatic",
    "pouliquen_forterre": {"phi1_deg": 25, "phi2_deg": 37, "phi3_deg": 27, "beta": 0.65, "length_m": 0.5}
  },
  "numerics": {"dx": 10},
  "t_end": 120
}
```

**Two-phase flow in the original Titan2D**

```json
{
  "name": "Two-phase",
  "dem_id": "dem-56c866fad8",
  "model": "pitman-le",
  "piles": [{"lon": -103.618576, "lat": 19.511147, "height": 30, "radius": 55, "solid_fraction": 0.7}],
  "domain": {"west_km": 1.6, "east_km": 0.6, "south_km": 1.6, "north_km": 0.6},
  "material": {"phi_bed_deg": 27, "phi_int_deg": 37},
  "numerics": {"engine": "titan2d", "dx": 10},
  "t_end": 120
}
```

## Lahar fields

The body of [Submit a lahar](#submit-a-lahar), and `request` in responses. Set `energy_cone`, `points` or both, or set `source` alone.

### Lahar

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `schema_version` | integer | `1` | 1 | Version of this format |
| `name` | string | `"Lahar"` | 1–120 characters | Title |
| `dem_id` | string | **required** | 1–64 characters | DEM to use |
| `domain` | [domain](#domain) | see [domain](#domain) | — | Area. Its anchor defaults to the apex, or to the first point without a cone |
| `dx` | number or null | `null` | ≥ 2.5, ≤ 500 | Grid spacing [m]; null: the resolution of the DEM, but at least 2.5 m. Coarser cells lose channels |
| `energy_cone` | [energy_cone](#energy_cone) or null | `null` | — | Finds the starting points, unless `points` gives them |
| `source` | [source](#source) or null | `null` | — | Start from the deposit of a simulation, instead of `energy_cone`, `points` and `volumes_m3` |
| `points` | array of [points](#measurementspoints) | `[]` | up to 50 | Starting points, each with its own name. They replace those of the cone |
| `snap_distance_m` | number | `100.0` | ≥ 0, ≤ 5000 | Move each of `points` to the nearest stream within this distance [m] |
| `volumes_m3` | array of numbers | `[100000.0, 1000000.0, 10000000.0]` | 1–6 different values, > 0, ≤ 10¹⁰ | Volumes that every starting point releases [m³]. Empty with `source` |
| `flow_type` | `lahar` / `debris` / `pyroclastic` / `custom` | `"lahar"` | — | Sets `c1` and `c2`: lahar 0.05 and 200, debris 0.1 and 20, pyroclastic 0.05 and 35. See [their sources and ranges](Laharz.md#coefficients) |
| `c1` | number or null | `null` | > 0, ≤ 10 | Cross-section area divided by V^(2/3). Only for `custom`, which needs it |
| `c2` | number or null | `null` | > 0, ≤ 10000 | Planimetric area divided by V^(2/3). Only for `custom`, which needs it |
| `diagonal` | `corrected` / `laharz` | `"corrected"` | — | Cross-sections of diagonal channels. `corrected`: across the valley, with true cell widths. `laharz`: as in LaharZ 2.1.4 |
| `flow_directions` | `laharz` / `steepest` | `"laharz"` | — | `laharz`: water runs to the lowest neighbour, as in LaharZ 2.1.4. `steepest`: down the steepest slope |
| `stream_threshold` | integer | `1000` | ≥ 1, ≤ 10000000 | A stream has more cells than this upstream. The same number is a smaller area when the cells are smaller |
| `sea_level_m` | number | `0.0` | ≥ -500, ≤ 9000 | Ground at or below this height is sea, where lahars stop [m] |
| `level_step_m` | number | `1.0` | ≥ 0.01, ≤ 100 | Step in which the level rises while a cross-section fills [m] |
| `uncertainty` | object or null | `null` | — | Also map the [chance](#uncertainty) that a lahar of each volume covers a place. A preview ignores it |

A lahar can have at most 500 starting points.

### energy_cone

A cone from the summit. Lahars start where streams leave it.

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `lon` | number | **required** | ≥ -180, ≤ 180 | Longitude of the apex |
| `lat` | number | **required** | ≥ -90, ≤ 90 | Latitude of the apex |
| `search_radius_m` | number | `0.0` | ≥ 0, ≤ 5000 | Move the apex to the highest ground within this distance north, south, east and west [m]; 0 keeps it in place |
| `extra_height_m` | number | `0.0` | ≥ 0, ≤ 5000 | Height of the cone above the apex [m] |
| `hl` | number | `0.2` | > 0, ≤ 2 | Slope of the cone, H/L. A smaller value gives a wider cone |

### source

The deposit of a completed simulation. Lahars start where streams leave the area that the flow covered (deeper than 0.1 m). A stream that meets the flow again further down starts a lahar only at its last exit, so no deposit counts twice. The volume of a lahar is the deposit that drains through its starting point × fraction × `bulking_factor`.

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `simulation_id` | string | **required** | 1–64 characters | Completed simulation. It may use another DEM of the same area |
| `fractions` | array of numbers | `[0.1, 0.25, 0.5]` | 1–6 different values, > 0, ≤ 1 | Shares of the deposit that become a lahar. **The defaults are examples, not measured values** |
| `bulking_factor` | number | `1.0` | ≥ 1, ≤ 10 | Lahar volume divided by the volume of deposit in it. Water and eroded ground make it larger |
| `min_volume_m3` | number | `10000.0` | ≥ 0, ≤ 10¹⁰ | Leave out lahars smaller than this [m³] |
| `add_deposit_to_terrain` | boolean | `false` | — | Lay the deposit on the DEM before the search for streams, which it can then block or turn |

`source` needs `domain.center_lon` and `domain.center_lat`. The lahar keeps a copy of the deposit when you submit it, so you can delete the simulation and still run the lahar again.

```json
{
  "dem_id": "dem-f77af7d37d",
  "domain": {"center_lon": 112.9225, "center_lat": -8.16, "west_km": 15, "east_km": 15, "south_km": 15, "north_km": 15},
  "source": {"simulation_id": "7f5416a51f5b", "fractions": [0.1, 0.5], "bulking_factor": 1.5}
}
```

### uncertainty

The chance that a lahar of each volume covers a place, **if** one starts at the point. Observed flows of one volume differ in cross-section and in covered area; the server runs each lahar many times with that scatter and counts how often it covers each cell. With several points, the map shows the largest chance of any one point.

The chance covers the scatter of the two LaharZ equations only: not the volume, the terrain or how likely a lahar is. It assumes that cross-section and covered area scatter independently.

| Field | Type | Default | Limits | Description |
|---|---|---|---|---|
| `samples` | integer | `200` | ≥ 50, ≤ 1000 | Lahars that run for each point and volume. More give a smoother map and take longer |
| `section_factor` | number or null | `null` | ≥ 1, ≤ 10 | Factor of error of the cross-section, for one standard deviation. Null: the published one, 2.2 for `lahar` and 2.8 for `debris` |
| `area_factor` | number or null | `null` | ≥ 1, ≤ 10 | Factor of error of the covered area, for one standard deviation. Null: the published one, 1.9 for `lahar` and 2.1 for `debris` |

Set both factors or neither. No scatter is published for `pyroclastic`, so it needs both, and so does `custom`; without them, the request gets `422`. The published factors come from Griswold and Iverson (2008).

## Response objects

### DEM object

| Field | Type | Description |
|---|---|---|
| `id` | string | Use it as `dem_id` in scenarios |
| `name` | string | Display name |
| `source` | `builtin` / `upload` | `upload`; `builtin` only for DEMs of old versions |
| `status` | `processing` / `ready` / `failed` | Only a `ready` DEM can be used |
| `files` | array of strings | Names of the uploaded tiles |
| `info` | [DEM info](#dem-info) or null | Details; null until ready |
| `error` | string or null | Why processing failed, else null |
| `created_at` | string | Time, UTC |
| `updated_at` | string | Time of the last change, UTC |
| `jobs` | integer | Number of simulations and lahars that used this DEM |
| `material_jobs` | integer | Simulations that used its material map, which locks the map |

### DEM info

| Field | Type | Description |
|---|---|---|
| `crs` | string | Coordinate system |
| `bounds` | array of 4 numbers | West, south, east, north in units of `crs` |
| `bounds_lonlat` | array of 4 numbers | West, south, east, north in degrees |
| `res` | array of 2 numbers | Pixel width and height in units of `crs` |
| `res_m` | number | Approximate pixel size [m] |
| `shape` | array of 2 integers | Rows and columns |
| `nan_fraction` | number | Share of pixels without data |
| `summit` | array of 3 numbers | Longitude, latitude and elevation [m] of the highest point |
| `zmin` | number | Lowest elevation [m] |
| `sha256` | string | Checksum of the joined DEM |
| `tiles` | integer | Number of tiles |
| `crs_assumed` | boolean | True when the files had no coordinate system and one was assumed |
| `material` | [material map](#dem-info) or null | Material map: `filename`, `shares` (share of the DEM per code), `unclassified` (share without a class) and `sha256`; null without a map |

### Simulation object

| Field | Type | Description |
|---|---|---|
| `id` | string | Identifier |
| `name` | string | Name from the scenario |
| `dem_id` | string | DEM of the run |
| `status` | `queued` / `running` / `completed` / `failed` / `cancelled` / `interrupted` | State of the run |
| `scenario` | [scenario](#scenario) | The complete scenario, with all defaults filled in |
| `progress` | [progress](#progress) | Live figures |
| `provenance` | object or null | Versions, DEM checksum and calculation settings; null until the run starts |
| `grid` | [grid](#grid) or null | Grid of the calculation; null until the run starts |
| `parent_job_id` | string or null | The run this one repeats, else null |
| `external_ref` | string or null | Your own ID, given when the run was submitted, else null |
| `created_at` | string | Submitted, UTC |
| `started_at` | string or null | Started, UTC, or null |
| `finished_at` | string or null | Ended, UTC, or null |
| `error` | string or null | Why the run failed, else null |
| `cancel_requested` | boolean | True after a cancel request |
| `artifacts` | array of strings | Downloadable artifact names |

### Lahar object

| Field | Type | Description |
|---|---|---|
| `id` | string | Identifier |
| `name` | string | Name from the settings |
| `dem_id` | string | DEM of the lahar |
| `status` | `queued` / `running` / `completed` / `failed` / `cancelled` / `interrupted` | State of the run |
| `progress` | object | `fraction`: finished share of the work, 0 to 1. `elapsed_s`: calculation time so far [s]. `eta_s`: rough remaining time [s], or null |
| `parent_job_id` | string or null | The lahar this one repeats, else null |
| `external_ref` | string or null | Your own ID, given when the lahar was submitted, else null |
| `created_at` | string | Submitted, UTC |
| `started_at` | string or null | Started, UTC, or null |
| `finished_at` | string or null | Ended, UTC, or null |
| `error` | string or null | Why the lahar failed, else null |
| `cancel_requested` | boolean | True after a cancel request |
| `request` | [lahar](#lahar) | The settings, with all defaults filled in |
| `provenance` | object or null | Versions, method and DEM checksum; null until the run starts |
| `grid` | [grid](#grid) or null | Grid of the calculation; null until the run starts |
| `artifacts` | array of strings | Downloadable artifact names |

### progress

| Field | Type | Description |
|---|---|---|
| `fraction` | number | Share of the simulated time that is done, 0 to 1 |
| `sim_t` | number | Simulated time reached [s] |
| `t_end` | number | Simulated time to reach [s] |
| `steps` | integer | Calculation steps so far |
| `frames` | integer | Saved states so far |
| `elapsed_s` | number | Calculation time so far [s] |
| `eta_s` | number or null | Rough remaining time [s], or null |
| `hmax` | number or null | Max depth in the latest frame [m] |
| `umax` | number or null | Max speed in the latest frame [m/s] |
| `runout` | number or null | Runout in the latest frame [m] |
| `area` | number or null | Area deeper than 0.1 m in the latest state [km²] |
| `vol_in_domain` | number or null | Volume inside the domain, as a fraction of `released_m3` |
| `vol_out` | number or null | Fraction that left the domain |
| `released_m3` | number or null | Volume released so far [m³] |
| `phase` | object of numbers or null | Two-phase flow only: figures for solid and fluid; else null |

### grid

| Field | Type | Description |
|---|---|---|
| `nx` | integer | Columns, west to east |
| `ny` | integer | Rows, south to north |
| `dx` | number | Cell size [m] |
| `x0` | number | East coordinate of the south-west cell centre [m] |
| `y0` | number | North coordinate of the south-west cell centre [m] |
| `crs` | string or null | Coordinate system, a local UTM zone |
| `bounds` | array of numbers | West, south, east, north [m] |
| `bounds_lonlat` | array of numbers or null | West, south, east, north in degrees |
| `zmin` | number | Lowest elevation [m] |
| `zmax` | number | Highest elevation [m] |

### Decode grids

The grids in the [terrain preview](#get-a-terrain-preview) and the [result](#get-the-result-grids) are compressed with zlib and written as base64. Rows run from south to north, columns from west to east.

| Grid | Type | Value |
|---|---|---|
| `terrain` | uint16, little-endian | `zmin + q / 65535 · (zmax − zmin)` [m] |
| `depth`, `hmaxField` | uint8 | `(q / 255)² · hmax` [m] |
| `speed` | uint8 | `q / 255 · vmax` [m/s] |
| `classes` | uint8 | class code, 0 for none |
| `valid` | bits, highest first | 1 where there is data |

```python
import base64, zlib
import numpy as np

def grid(text, dtype="u1"):
    return np.frombuffer(zlib.decompress(base64.b64decode(text)), dtype)

m = result["meta"]
terrain = m["zmin"] + grid(result["terrain"], "<u2").reshape(m["ny"], m["nx"]) / 65535 * (m["zmax"] - m["zmin"])
depth = (grid(result["depth"]).reshape(m["nframes"], m["ny"], m["nx"]) / 255.0) ** 2 * m["hmax"]
```
