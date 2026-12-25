# Saved results of the original LaharZ 2.1.4

titan3d's lahar zones are compared with these files, so the original is not needed.
The cases are listed in `tests/laharz_reference_cases.py`.

LaharZ is by Keith Blair, Apache License 2.0:
https://github.com/Keith1815/laharz, commit `d98533e64f12e36d0d2c9871f371c7fb24316a58`.
`tests/run_original_laharz.py` runs its calculation unchanged, without its window.

| File | Content |
|---|---|
| `<terrain>-drainage.npz` | Input: filled cells and their heights, flow directions (1 NE, then anticlockwise to 8 E; 0 none) and streams (more than 1,000 upstream cells) |
| `<terrain>-richdem.npz` | The directions and streams that LaharZ makes itself, with RichDEM |
| `<case>.npz` | LaharZ's results: proximal zone, cone edge, starting points (row, column), and the cells of each flow by point and volume. Masks are packed bits |

The terrain is `colima.tif` and `semeru.tif` in `tests/titan2d_reference`. Rows run from
north to south. The sea level of `colima-sea` and the gap of `colima-nodata` are made up.
These cases check the calculation; they are not hazard scenarios.

To rebuild the files, from `backend/`:

    uv run python tests/build_laharz_reference.py

- `--demnas` runs the same comparison on five DEMNAS tiles of Semeru, with complete
  lahars. Its files stay in `tests/out_laharz_reference`, which Git ignores.
- `--chain` lets LaharZ make its own streams with RichDEM, in Docker, and reports how they
  differ. RichDEM sends water to the lowest neighbour; standard D8, used for the
  `-drainage` files, takes the steepest slope.
