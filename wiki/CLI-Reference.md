# CLI Reference

Every `titan3d` command, with its arguments, options and defaults. For the HTTP API, see the [API Reference](API-Reference.md).

## Contents

| Command | Use it to |
|---|---|
| [`serve`](#titan3d-serve) | Start the web app and the API |
| [`api serve`](#titan3d-api-serve) | Start only the API |
| [`run`](#titan3d-run) | Run one simulation without a server |
| [`lahar run`](#titan3d-lahar-run) | Find lahar zones without a server |
| [`init-config`](#titan3d-init-config) | Write a scenario template |
| [`stitch-dem`](#titan3d-stitch-dem) | Join terrain tiles into one file |
| [`example colima`](#titan3d-example-colima) | Download example terrain and a scenario |
| [`titan2d setup`](#titan3d-titan2d-setup) | Install the original Titan2D engine |
| [`env init`](#titan3d-env-init) | Create the settings file |
| [`openapi`](#titan3d-openapi) | Write the API schema |
| [`database`](#database) | Update, check, back up and move the database |
| [`token`](#access-tokens) | Give programs such as Signals access to the API |
| [`build`](#titan3d-build) | Make the PyPI package (git checkout only) |

## Basics

With an installed copy (`uv tool install --python 3.14 titan3d`), type `titan3d` in any folder. In a git checkout, run the commands from `backend/` with [uv](https://docs.astral.sh/uv/):

```bash
cd backend
uv run titan3d --help
uv run titan3d run --help      # help for one command
```

- `-h` or `--help` works after every command. `titan3d --version` prints the version.
- Relative paths start at the folder you run the command from.
- `.env` and `output/` are in the project folder: the repository root in a git checkout, or the folder you start an installed copy in. Choose another with `titan3d --home PATH <command>`, before the command name, or with the environment variable `TITAN3D_HOME`.
- Settings come from the environment and the `.env` file in the project folder. See [Backend](Backend.md#configuration) for the list.

| Exit code | Meaning |
|---|---|
| 0 | Done |
| 1 | The command failed, or you answered no to a question. The reason is printed |
| 2 | An argument or option is missing or wrong |

## Server

### `titan3d serve`

Starts the API and the built web page. It prints the output folder. In a git checkout, build the page first, with `npm run build` in `frontend/`; the PyPI package includes it.

| Option | Default | Meaning |
|---|---|---|
| `--host` | `TITAN3D_HOST`, 127.0.0.1 | Address to listen on. `0.0.0.0` accepts other computers |
| `--port` | `TITAN3D_PORT`, 8000 | Port |
| `--reload` | off | Restart when the code changes. For development only |

```bash
uv run titan3d serve --port 8080
```

### `titan3d api serve`

Starts the API without the web page. It needs no Node.js.

| Option | Default | Meaning |
|---|---|---|
| `--host` | `TITAN3D_HOST`, 127.0.0.1 | Address to listen on |
| `--port` | `TITAN3D_PORT`, 8000 | Port |
| `--reload` | off | Restart when the code changes. For development only |

## Simulations

### `titan3d run`

Runs one scenario and writes its results to a folder. It needs no server and no database, and the run does not appear in the web app.

| Option | Default | Meaning |
|---|---|---|
| `--dem` | required | Terrain: one GeoTIFF, or a folder of tiles, which are joined first |
| `-c`, `--config` | the Semeru example | Scenario file (YAML). The example needs terrain that covers Semeru |
| `--material` | none | [Material map](Material-Map.md) (GeoTIFF), used with `bed_classes` in the scenario. Give both or neither |
| `-o`, `--out` | `output/runs/cli-<time>` | Folder for the results |
| `--engine` | from the scenario | `titan2d-method`: Titan3D. `titan2d`: the original Titan2D 4.2.0, which needs Docker and [`titan2d setup`](#titan3d-titan2d-setup) |
| `--dx` | from the scenario | Grid spacing in metres |
| `--amr`, `--no-amr` | from the scenario | Turn the adaptive mesh on or off. Not for `titan2d`, which always has its own |
| `--backend` | from the scenario | `numba` (fast) or `numpy` (slow, for checks) |
| `--precision` | from the scenario | `float64`, or `float32` for two-phase flow only |
| `--n-jobs` | from the scenario | CPUs to use, from 1 to all but two |

An option replaces the same value in the scenario file.

```bash
uv run titan3d run --config scenario.yaml --dem ../dem/merapi/ --dx 10 -o ../results/merapi
uv run titan3d run --config scenario.yaml --dem dem.tif --n-jobs 4
```

**CPUs.** `--n-jobs` sets `numerics.n_jobs` of the scenario.

- Two CPUs always stay free for other work: on a computer with 20 CPUs the limit is 18. With three CPUs or fewer, the limit is 1.
- Without a number, Titan3D uses the limit. The original Titan2D uses `TITAN3D_NATIVE_TITAN2D_THREADS`, 4 by default.
- A number above the limit stops the command before it reads the terrain.
- More CPUs do not change the result, and they save less time than you may expect: a 150 s Colima run with 5 m cells took 204 s with 2 CPUs and 188 s with 18.
- Titan3D's experimental two-phase solver uses several CPUs only with `--n-jobs` from 2 to 8. The `numpy` backend ignores the number.

The command prints the progress, then a summary as JSON. The folder holds the GeoTIFF, GeoJSON and KML results, the scenario, the log
and, for a tile folder, the joined terrain (`mosaic.tif`).

### `titan3d lahar run`

Finds the areas that lahars can cover, after LaharZ, and writes them to a folder. It needs a DEM; a simulation is optional. The result has no depth, speed or arrival time; [Lahar zones](Laharz.md) explains the method and its limits.

| Option | Default | Meaning |
|---|---|---|
| `-c`, `--config` | required | Settings (YAML): your own, or `lahar.yaml` from an earlier run |
| `--dem` | required | Terrain: one GeoTIFF, or a folder of tiles, which are joined first |
| `-o`, `--out` | `output/runs/cli-<time>` | Folder for the results |
| `--flow` | none | Folder of a completed Titan3D run, such as `output/runs/<id>`. Its deposit feeds the lahars of a config with a [`source`](API-Reference.md#source) |

```bash
uv run titan3d lahar run --config lahar.yaml --dem ../dem/semeru/ -o ../results/semeru-lahar
```

A small `lahar.yaml` for Semeru. Everything left out gets its [default](API-Reference.md#lahar-fields):

```yaml
name: Semeru lahar
dem_id: local          # required, but the command uses --dem
domain: {west_km: 14, east_km: 14, south_km: 14, north_km: 5}
energy_cone: {lon: 112.92308, lat: -8.10842, hl: 0.3}
volumes_m3: [100000, 1000000, 10000000]
```

To map the [chance](Laharz.md#chance-maps) of each volume as well, add:

```yaml
uncertainty: {samples: 200}
```

The flow types `pyroclastic` and `custom` have no published scatter, so they also need your own `section_factor` and [`area_factor`](API-Reference.md#uncertainty).

**Save** in the Lahar tab writes such a file, and **Load** reads it.

The folder holds the zones as GeoTIFF, GeoJSON and KML, the chance maps if you asked for them, the starting points, the streams, a summary, the settings and the log. The API Reference lists [every file](API-Reference.md#download-a-lahar-file). The command has no limit on the grid size: 25 million cells need about 1.6 GB of memory, and chance maps up to 1 GB more.

### `titan3d init-config`

Writes the default scenario as a YAML file with a comment for every field.

| Option | Default | Meaning |
|---|---|---|
| `-o`, `--out` | `scenario.yaml` | File to write. An existing file is replaced |

## Terrain and examples

### `titan3d stitch-dem`

Joins GeoTIFF tiles into one file and prints its size, resolution and coordinate system.

| Argument or option | Default | Meaning |
|---|---|---|
| `INPUTS...` | required | Files, or folders with `*.tif` files |
| `-o`, `--out` | required | GeoTIFF to write |

```bash
uv run titan3d stitch-dem ../dem/merapi/ -o merapi.tif
```

### `titan3d example colima`

Downloads the terrain, material map and scenario of the Colima example (2 MB), then prints the command that runs it. The material map is made up: elevation bands, not geology.

| Option | Default | Meaning |
|---|---|---|
| `-o`, `--out` | `colima-example` | New folder for the files |
| `--archive` | download | Use an example package that you already have |

## Setup

### `titan3d titan2d setup`

Checks Docker and the original Titan2D 4.2.0, and installs what is missing. This engine is optional: without it, the web app offers only Titan3D.

| Option | Default | Meaning |
|---|---|---|
| `--check` | off | Only report what is installed. Exit code 1 when something is missing |
| `-y`, `--yes` | off | Do not ask before installing or starting Docker. On Windows this also accepts the Docker Desktop licence |
| `--archive` | download | Use a Titan2D package that you already have |

```bash
uv run titan3d titan2d setup --check
uv run titan3d titan2d setup
```

### `titan3d env init`

Creates `.env` in the [project folder](#basics) from the example. It stops if the file exists.

| Option | Default | Meaning |
|---|---|---|
| `--force` | off | Replace an existing `.env` |

### `titan3d build`

Makes the PyPI package with the web UI in `backend/dist/`, and checks it in clean environments. It publishes nothing. Only in a git checkout; it needs Node.js. No options. See [Releasing](Releasing.md).

### `titan3d openapi`

Writes the OpenAPI schema of the HTTP API. Run it after an API change, then `npm run gen:api` in `frontend/`.

| Option | Default | Meaning |
|---|---|---|
| `-o`, `--out` | `openapi.json` | File to write |

## Database

These commands use the database from your settings (SQLite or MySQL). **Stop the server first**, except for `status`, `history` and `check`. See
[database management](../deploy/README.md#database-management) for the steps on a server.

`drop`, `fresh` and `rollback` delete data. They work only with `APP_ENV=local` and `APP_DEBUG=True`, and ask first.

### `titan3d database migrate`

Updates the tables to the version this program needs. No options. A local server does this when it starts; on staging and production, run it yourself.

### `titan3d database status`

Shows the database, its current version and the newest version. No options.

### `titan3d database history`

Lists the available versions. No options.

### `titan3d database check`

Tests the connection and the version. No options. Exit code 1 when either is wrong.

### `titan3d database backup`

Writes a ZIP file with the database records, the terrain and the runs.

| Option | Default | Meaning |
|---|---|---|
| `-o`, `--out` | `output/backups/titan3d-<time>.zip` | File to write. It must not exist yet |

### `titan3d database restore`

Restores a backup. The database and the terrain and run folders must be empty, and the backup must come from the same database version.

| Argument | Default | Meaning |
|---|---|---|
| `ARCHIVE` | required | ZIP file from `database backup` |

### `titan3d database transfer`

Copies everything from one installation to another, for example from SQLite to MySQL. The target must be empty.

| Option | Default | Meaning |
|---|---|---|
| `--source-env` | required | Settings file (`.env`) of the installation to copy from |
| `--target-env` | required | Settings file of the installation to copy to |

```bash
uv run titan3d database transfer --source-env sqlite.env --target-env mysql.env
```

### `titan3d database migrate-output`

Copies an older SQLite installation to a new output folder.

| Option | Default | Meaning |
|---|---|---|
| `--from` | required | Old folder, with `titan3d.db` |
| `--to` | required | New, separate folder |

### `titan3d database rollback`

Undoes the latest migration. Deletes data; local only.

| Option | Default | Meaning |
|---|---|---|
| `--yes` | off | Do not ask |

### `titan3d database drop`

Deletes the Titan3D tables. The terrain and run files stay. Local only.

| Option | Default | Meaning |
|---|---|---|
| `--yes` | off | Do not ask |

### `titan3d database fresh`

Deletes the tables and creates them again, empty. The terrain and run files stay. Local only.

| Option | Default | Meaning |
|---|---|---|
| `--yes` | off | Do not ask |

### `titan3d database revision`

Creates a migration file. For developers who change the tables.

| Option | Default | Meaning |
|---|---|---|
| `-m`, `--message` | required | Short description |
| `--autogenerate` | off | Fill the file from the difference between the database and the code |

## Access tokens

A token lets a program such as Signals use the API. Titan3D asks for one unless `APP_ENV=local`; see [Connect](API-Reference.md#connect).

These commands work while the server runs, and take effect at once. Run them on the server, with its `.env`. Update the database first with [`titan3d database migrate`](#titan3d-database-migrate).

A program renews its own token through the [API](API-Reference.md#token), so you normally need only `create`, once.

### `titan3d token create`

Creates a token and prints it once. Titan3D stores only a hash, so copy it now. Each name can have one valid token.

| Option | Default | Meaning |
|---|---|---|
| `--name` | required | Program that uses it: 1–64 letters, digits, `.`, `_` or `-` |
| `--ttl` | 90 | Lifetime in days, 1–3650. Renewals through the API keep it |

```bash
uv run titan3d token create --name signals
```

Only the token goes to the standard output; the message goes to the error output. So a script can store it: `titan3d token create --name signals > token.txt`.

### `titan3d token list`

Shows the name, end date, creation date and last use of every token, never the token itself. No options. During a renewal, one name has two lines.

### `titan3d token refresh`

Replaces a token by hand, also an expired one. The old token works until the new one is first used, and 24 hours longer, but never past its own end date.

| Argument or option | Default | Meaning |
|---|---|---|
| `NAME` | required | Name of the token |
| `--ttl` | 90 | Lifetime of the new token in days |

### `titan3d token revoke`

Ends all tokens of a name at once. Use it when a token has leaked, then create a new one.

| Argument | Default | Meaning |
|---|---|---|
| `NAME` | required | Name of the token |
