# Installation

titan3d runs on Windows, Linux and Macs with Apple silicon (macOS 15 or newer). You need only [uv](https://docs.astral.sh/uv/) 0.11 or newer, which also installs Python. GDAL and a compiler are not needed.

- [Install the package](#install-the-package): to use titan3d
- [Install from source](#install-from-source): to develop it, or to use the newest code
- [Start the server](#start-the-server)
- [Update](#update)
- [Install the original Titan2D engine (optional)](#install-the-original-titan2d-engine-optional): for two-phase flow

For a shared server, continue with [deployment](../deploy/README.md).

## Install the package

```bash
uv tool install --python 3.14 titan3d
titan3d serve                             # http://127.0.0.1:8000
```

The package includes the web app. Keep `--python 3.14`: titan3d does not work on Python 3.15 yet, because h5py has no ready-made package for it.

To use titan3d in your own Python project, run `uv add titan3d`, then `uv run titan3d serve`. `import titan3d` works too.

An installed copy keeps `.env` and `output/` in **the folder you start it in**. Choose another folder with `titan3d --home PATH serve` or the environment variable `TITAN3D_HOME`.

## Install from source

You also need [Node.js](https://nodejs.org/) 22 or newer, to build the web app.

```bash
git clone https://github.com/martanto/titan3d.git
cd titan3d

# 1. web app (build once)
cd frontend
npm ci
npm run build

# 2. backend (creates backend/.venv with Python 3.12 and all dependencies)
cd ../backend
uv sync
```

Check the installation:

```bash
uv run titan3d --version
uv run pytest -q          # optional
```

The wiki writes commands as `uv run titan3d`, run from `backend/`. With an installed copy, type `titan3d` in any folder.

## Start the server

```bash
cd backend
uv run titan3d serve                     # web app and API, http://127.0.0.1:8000
uv run titan3d serve --host 0.0.0.0      # also for other computers on the network
uv run titan3d api serve                 # API only; needs no Node.js or web app
```

The API documentation is at http://127.0.0.1:8000/api/v1/docs. The [CLI Reference](CLI-Reference.md#server) lists the options.

**Settings** come from environment variables and `.env`. Create `.env` in the project folder with `uv run titan3d env init`. [Deployment](../deploy/README.md#settings) explains every setting: output folder, database, simultaneous runs, limits for grids, run time and uploads, access tokens and passwords.

**Sharing the server:** with `APP_ENV=local` anyone who can reach it can use it. Before you open it to other computers or programs, set `APP_ENV=production` and follow [Deployment](../deploy/README.md).

**Restarts** interrupt running simulations. The server marks them *interrupted*; restart them with **Run again**.

## Update

**Installed copy:** run `uv tool upgrade titan3d`, or `uv lock --upgrade-package titan3d` in your own project.

**Git checkout:** stop the server, then run from the project root:

```bash
git pull
cd frontend
npm ci
npm run build
cd ../backend
uv sync
```

A local installation updates its database when it starts. **From 1.2 to 1.3:** the database stays the same, and backups made with 1.2 still work. To see cross-sections of a lahar from 1.2, run it again. [Upgrade to 1.3](../deploy/README.md#upgrade-to-13) has the details. **From 1.1 to 1.2:** 1.2 cannot restore a backup made with 1.1, so make a new one after updating; on a server, follow [Upgrade to 1.2](../deploy/README.md#upgrade-to-12). **From 1.0.x to 1.1:** read [Upgrade to 1.1](../deploy/README.md#upgrade-to-11) first if you use `APP_ENV=staging` or `production`, Docker, or another program that calls the API. 1.1 cannot restore a backup made with 1.0.x, so make a new one after updating. With `APP_ENV=staging` or `production`, first make a [backup](CLI-Reference.md#titan3d-database-backup), then run `uv run titan3d database migrate`.

## Install the original Titan2D engine (optional)

Install the original engine for **two-phase flow**, or to compare its single-phase results with those of titan3d. Nothing else needs it.

Titan2D 4.2.0 is a Linux program, so it runs in Docker on every platform. It needs:

- **Docker**, with its engine running. The Docker command-line client alone is not enough.
- **The Titan2D toolchain**: the official `titan` program and its libraries, repackaged for titan3d. The download is 51 MB and takes about 150 MB on disk.

**1. Run setup** from `backend/`:

```bash
uv run titan3d titan2d setup
```

Setup installs only what is missing, and asks before it installs or starts Docker:

| | Windows | Linux | macOS |
|---|---|---|---|
| Installs Docker with | Docker Desktop, through `winget` | Docker's official script (needs `sudo`) | Colima and the Docker client, through Homebrew |
| Afterwards | Restart Windows if asked, open Docker Desktop once, then run setup again in a new terminal | If permission is denied, run `sudo usermod -aG docker $USER` and log in again | Keep the project in your home folder, the only one Colima shares |
| Tested | Yes | Not yet | Not yet; Apple silicon is slower because it emulates x86-64 |

You can also [install Docker yourself](https://docs.docker.com/get-started/get-docker/), start it, and then run setup. Setup downloads the runtime image (Ubuntu 18.04, about 100 MB) and the toolchain, and checks the toolchain's SHA-256.

**2. Check it** with this command, or on the **System** page of the app:

```bash
uv run titan3d titan2d setup --check
```

```
[ok] Docker: Installed
[ok] Docker engine: Running, version 29.10.2
[ok] Runtime image: Ubuntu 18.04, available
[ok] Titan2D 4.2.0 toolchain: .../output/titan2d-toolchain
```

**3. Use it.** **Original Titan2D 4.2.0** now appears under **Solver** in Setup. On the command line, add `--engine titan2d` to `titan3d run`.

**Server without internet:** download [`titan2d-runtime-4.2.0-r1.tar.gz`](https://github.com/martanto/titan3d/releases/tag/titan2d-runtime-4.2.0-r1) on another computer and pass it with `--archive FILE`. The runtime image must already be in Docker.

Setup puts the toolchain in `output/titan2d-toolchain/`; `TITAN3D_NATIVE_TITAN2D_TOOLCHAIN` changes that. See the [original engine guide](Titan2D-Native-Engine.md) for how it works, and [Troubleshooting](Troubleshooting.md) for problems.
