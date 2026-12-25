# titan3d

**titan3d** is a Python re-implementation of the [Titan2D](https://github.com/titan2d/titan2d) depth-averaged granular-flow model. It simulates volcanic mass flows, such as block-and-ash flows and debris avalanches, over real terrain. It also maps the ground that lahars can cover, with the method of [LaharZ](https://github.com/Keith1815/laharz). The package includes a web app, a REST API and a command line.

![Setup view with terrain, a collapse pile and the scenario form](https://raw.githubusercontent.com/martanto/titan3d/main/assets/setup.png)

Results are model output, not official hazard maps.

## Install

With [uv](https://docs.astral.sh/uv/), on Windows, Linux or a Mac with Apple silicon (macOS 15 or newer). Node.js and GDAL are not needed.

**As an app:**

```bash
uv tool install --python 3.14 titan3d
titan3d serve
```

To try it without installing, use `uvx --python 3.14 titan3d serve`.

**In your own Python project**, to use it in scripts and notebooks as well:

```bash
uv init --python 3.14 my-project     # skip this in an existing project
cd my-project
uv add titan3d
uv run titan3d serve
```

titan3d needs Python 3.11 to 3.14. Python 3.15 does not work yet, because h5py has no ready-made package for it; `--python 3.14` avoids that, and uv downloads that Python if needed.

Then open http://127.0.0.1:8000 and upload a GeoTIFF elevation model in Setup → Terrain. The API documentation is at http://127.0.0.1:8000/api/v1/docs.

## Where your files go

titan3d uses **the folder you start it in**: settings are read from `.env`, and the database, terrain, runs, logs and backups go to `output/`. Started in `D:\Test`, it writes to `D:\Test\output`. Start it in the same folder next time to see the same runs.

To choose the folder yourself:

| Way | Effect |
|---|---|
| `titan3d --home PATH serve` | Use `PATH` for `.env` and `output/`. Works with every command |
| `TITAN3D_HOME=PATH` (environment variable) | The same, without typing it each time |
| `TITAN3D_OUTPUT_DIR=PATH` (environment or `.env`) | Move only the output |

`titan3d env init` creates a `.env` file with every setting and its default.

## Command line

```bash
titan3d init-config -o scenario.yaml                 # scenario template
titan3d run --config scenario.yaml --dem dem.tif     # run without the server
titan3d example colima                               # example terrain and scenario
titan3d api serve                                    # API without the web app
titan3d titan2d setup                                # optional original Titan2D engine (Docker)
titan3d --help
```

## Documentation

- [User guide](https://github.com/martanto/titan3d/blob/main/wiki/User-Guide.md)
- [Wiki](https://github.com/martanto/titan3d/blob/main/wiki/Home.md): model, parameters, architecture
- [CLI reference](https://github.com/martanto/titan3d/blob/main/wiki/CLI-Reference.md) and [API reference](https://github.com/martanto/titan3d/blob/main/wiki/API-Reference.md)
- [Deployment](https://github.com/martanto/titan3d/blob/main/deploy/README.md): servers, MySQL, access control

## Development

This folder of the [repository](https://github.com/martanto/titan3d) holds the solver (`src/titan3d/core/`), the API (`src/titan3d/api/`) and the database code (`src/titan3d/db/`). In a git checkout, `.env` and `output/` are in the repository root.

```bash
git clone https://github.com/martanto/titan3d.git
cd titan3d/frontend
npm ci && npm run build      # web UI
cd ../backend
uv sync
uv run titan3d serve
uv run pytest
```

### Build the package

You need uv, [Node.js](https://nodejs.org/) 22 or newer, and an internet connection. Stop `npm run dev` first, because the build reinstalls `node_modules`. Then, from `backend/`:

```bash
uv run titan3d build
```

This one command:

1. builds the web UI (`npm ci`, `npm run build`);
2. copies the UI and `.env.example` into the package, in `src/titan3d/_bundle/`;
3. builds the wheel and the source archive into `backend/dist/`, then removes `_bundle/`;
4. installs the wheel in temporary environments, with `uv tool install` and `uv add`, and checks that the app starts and serves the UI.

It stops with an error if a step or check fails, and it never publishes. Do not use plain `uv build` for a release: that package has no web UI.

To try the result yourself, run this in an empty folder:

```bash
uvx --python 3.14 --from PATH_TO_REPO/backend/dist/titan3d-1.2.1-py3-none-any.whl titan3d serve
```

To publish it, follow [Releasing](https://github.com/martanto/titan3d/blob/main/wiki/Releasing.md).

## Licence

[MIT](https://github.com/martanto/titan3d/blob/main/LICENSE). The calculation follows Titan2D, whose [licence](https://github.com/martanto/titan3d/blob/main/backend/LICENSE-TITAN2D.txt) is included. The lahar zones follow [LaharZ](https://github.com/Keith1815/laharz) by Keith Blair, under the [Apache License 2.0](https://github.com/martanto/titan3d/blob/main/backend/LICENSE-LAHARZ.txt). The licences of the web app's libraries are in the package.
