# Saved results of the original Titan2D 4.2.0

`tests/test_titan2d_reference.py` compares the Python engine with these files, so
Docker is not needed. The cases are listed in `tests/titan2d_reference_cases.py`.

| File | Content |
|---|---|
| `colima.tif` | 2.9 km square of Colima, 5 m pixels, EPSG:32613, cut from the DEM of Titan2D's Colima example |
| `semeru.tif` | 3.1 km square around the summit of Semeru, resampled to 10 m pixels, EPSG:32749, heights rounded to 0.1 m. Source: DEMNAS sheet 1607-44, Badan Informasi Geospasial (BIG), Indonesia |
| `<case>.npz` | Greatest depth and last depth [m]: means over 2 x 2 of Titan2D's finest cells (two-phase: greatest depth on the app's 10 m grid) |
| `reference.json` | Mesh, statistics at each second, and SHA-256 of the Titan2D program, terrain and input |

The runs last 20 s (two-phase: 8 s). They check the calculation; they are not hazard
scenarios, and the material map is made up.

To rebuild them, from `backend/` with Docker running:

    uv run titan3d titan2d setup
    uv run python tests/build_titan2d_reference.py

Results differ in the last digits when Titan2D uses more than one thread.
