# Troubleshooting

Find the message or symptom, then the fix. Commands are for a git checkout, from `backend/`; with an installed copy, type `titan3d` instead of `uv run titan3d`.

## Problems

| Symptom | Cause and fix |
|---|---|
| "The titan3d server is not reachable" | Start it with `uv run titan3d serve`. |
| UI shows "frontend build not found" / API only | Run `npm ci && npm run build` in `frontend/`, then start `titan3d serve`. |
| API request returns 404 after upgrading | Use `/api/v1` in the address of the client. Rebuild the web app if it is an older build. |
| API returns "Invalid host header" | Use a hostname or IP address that `APP_TRUSTED_HOSTS` allows. |
| Browser reports a CORS error | Check the browser origin (scheme, hostname and port) against `APP_CORS_ORIGIN`. |
| Readiness probe returns 503 | Check the connection to the database, then try again. |
| "No terrain yet" | Upload a DEM in Setup → Terrain. |
| "The tiles are probably too far apart" | The upload mixes distant areas. Upload each area as a separate DEM. |
| Upload fails: "CRS missing and bounds are not longitude/latitude" | Add a CRS to the GeoTIFF (for example `gdal_edit.py -a_srs EPSG:32749 tile.tif`). |
| "…% of the domain has no elevation data" | Shrink the domain extents on the named side, or use a DEM that covers the runout path. |
| The first run waits in "Compiling solver kernels" | Numba compiles once (about 10 s) and caches the result. |
| A run shows *interrupted* | The server stopped during the run. Press **Run again**. |
| Very short runout | φ<sub>bed</sub> is too high for the case. A Coulomb flow stops when H/L reaches about tan φ<sub>bed</sub>, so lower it. See [Calibration](Titan2D.md#calibration). |
| System shows "Docker engine: Not ready" | Docker is installed but not running. Start Docker Desktop (or `sudo systemctl start docker`, or `colima start`), then press **Re-measure**. |
| "Docker is in Windows container mode" | Run `docker desktop engine use linux`. |
| "This user may not access Docker" (Linux) | Run `sudo usermod -aG docker $USER`, then log in again. |
| Titan2D toolchain "is incomplete or from another version" | Move the named folder away and run `uv run titan3d titan2d setup` again. |
| "Original Titan2D crashed" | Read `native.log` in the run folder, then try **Run again**. |
| 3D view blank | The browser lacks WebGL 2. Use a current Chrome, Edge or Firefox. |

## Questions

**How long does a run take?** That depends on the number of cells and the simulated time. The Semeru default (1,100 × 1,000 cells at 20 m, 300 s) takes about two minutes on a 20-thread CPU. Halving the grid spacing takes about 8 times as long. Setup estimates the time before you run.

**Can I close the browser during a run?** Yes. The run continues on the server; open **Runs** later.

**Is the natural-colour terrain a satellite image?** No. titan3d synthesises it from the DEM (elevation, slope, curvature), and every caption says so. Results use a grey hillshade by default, to keep colour for the data.

**Where are my outputs?** In `output/runs/<run id>/`, in the repository of a git checkout or in the folder where you started an installed copy. You can also download them from Results. See [Output files](User-Guide.md#output-files).
