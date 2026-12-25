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
| API returns 401 "Authentication required" | Send an [access token](API-Reference.md#connect), or sign in with the Basic Auth password if one is set. For your own computer, use `APP_ENV=local`. |
| API returns 401 "The token is wrong, expired or revoked" | Create a new one with [`titan3d token create`](CLI-Reference.md#titan3d-token-create). |
| The web page answers only "Authentication required" | The server runs with `APP_ENV=staging` or `production`. Set `TITAN3D_BASIC_AUTH_USER` and `TITAN3D_BASIC_AUTH_PASSWORD`, then restart it. |
| "Database schema is missing or outdated" | Run `uv run titan3d database migrate`. |
| "Unsupported backup format or schema revision" | Another version of titan3d made the backup. Restore it with that version, then update. |
| "No terrain yet" | Upload a DEM in Setup → Terrain. |
| "The tiles are probably too far apart" | The upload mixes distant areas. Upload each area as a separate DEM. |
| Upload fails: "CRS missing and bounds are not longitude/latitude" | Add a CRS to the GeoTIFF (for example `gdal_edit.py -a_srs EPSG:32749 tile.tif`). |
| Upload fails: "has 3 bands; it must have exactly one" | The file is an image, or has extra bands. Export the elevation band alone (for example `gdal_translate -b 1 in.tif out.tif`). |
| Upload fails: "rotated or flipped" | Export the file with north at the top (for example `gdalwarp in.tif out.tif`). |
| Upload fails: "no map position" | The file does not say where it is. Export it from GIS as a GeoTIFF with coordinates. |
| Upload fails: "not a readable GeoTIFF" or "damaged or incomplete" | The file has another format, or was cut off. Export or copy it again. |
| "…% of the domain has no elevation data" | Shrink the domain extents on the named side, or use a DEM that covers the runout path. |
| "The grid has … cells; this server allows …" | Choose a larger grid spacing or a smaller area. An administrator can raise `TITAN3D_MAX_CELLS`, or `TITAN3D_MAX_LAHAR_CELLS` for lahars; `titan3d run` and `titan3d lahar run` have no limit. |
| "No stream leaves the energy cone inside this area" | Use a larger area, a higher H/L or a lower stream threshold, or set your own starting points. |
| "… lahars reach the edge of the terrain" | Their zones are too small. Use a larger area or DEM. |
| "… of the lahars behind the chance reach the edge of the terrain" | The chance near the edge can be too low, and beyond it nothing is known. Use a larger area or DEM. |
| "No scatter is published for flow_type …" | Enter your own factors of error for the section and the covered area, or turn the uncertainty off. |
| "A version before 1.3.0 calculated this lahar and did not keep its channels" | Press **Run again** to get its cross-sections. The zones stay the same. |
| "These coordinates are not longitude and latitude" | The file with points does not name its coordinate system. Enter its EPSG code, for example 32749 for UTM zone 49S. |
| "Smaller than 100,000 m³: …" | The lahar coefficients come from larger lahars. Read these zones with care, or raise the smallest lahar. |
| "Cross-sections of … fill fewer than 3 cells" | The grid sets the width of these zones. Use smaller cells or larger volumes. |
| "The Titan3D flow had not stopped" | The last state is not yet a deposit. Simulate a longer time, or choose a stopping rule. |
| "The deposit changes its volume by …" | Use a cell size closer to that of the Titan3D run. |
| The first run waits in "Compiling solver kernels" | Numba compiles once (about 10 s) and caches the result. |
| A run shows *interrupted* | The server stopped during the run. Press **Run again**. |
| A run fails with "Stopped after 6 h, the time limit of this server" | Use a coarser grid or a shorter time, or raise `TITAN3D_MAX_RUN_HOURS`. Its saved states are kept. |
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

**How deep or fast is the lahar?** The method does not say: it gives only the ground that a volume can cover. The level in a [cross-section](Laharz.md#cross-sections) is not a depth either. See the [limits](Laharz.md#limits).

**Does a chance map say how likely a lahar is?** No. It gives the chance that a lahar of that volume covers a place if it starts. See [Chance maps](Laharz.md#chance-maps).

**Where are my outputs?** In `output/runs/<run id>/`, in the repository of a git checkout or in the folder where you started an installed copy. You can also download them from Results. See [Output files](User-Guide.md#output-files).
