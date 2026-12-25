"""Chance that a lahar of a given volume covers each cell, from many scattered runs.

Every release runs once per sample, with c1 and c2 multiplied by the scatter of
:mod:`titan3d.laharz.uncertainty`. The share of samples that cover a cell is its chance.
"""

from threading import Lock, Event, local
from dataclasses import dataclass
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait

import numpy as np

from titan3d.core.cpu import cpu_limit
from titan3d.core.grid import Grid
from titan3d.core.lahar import Release, Channels
from titan3d.laharz.zones import Diagonal, inundate
from titan3d.core.scenario import RunCancelled


LEVELS = (5, 50, 95)
"""Chances [%] that the exports outline."""
THREAD_MEMORY = 1_000_000_000
"""Most bytes that the work arrays of all threads may take."""
_BYTES_PER_CELL = 3  # of the two work arrays of a thread
_POLL_S = 0.5


@dataclass(frozen=True)
class ChanceMaps:
    """How many samples cover each cell; rows run from south to north, as in the grid.

    Attributes:
        samples: Lahars per release.
        counts: For each :attr:`Release.size`, smallest first, the largest number of
            samples of any one starting point that cover the cell.
        cut_off: For each release, the share of samples that the edge of the terrain
            cut off.
    """

    samples: int
    counts: dict[float, np.ndarray]
    cut_off: list[float]

    def percent(self, size: float) -> np.ndarray:
        return self.counts[size] * (100 / self.samples)

    def reached(self, size: float, level: int) -> np.ndarray:
        """Cells that a lahar covers with a chance of at least ``level`` percent."""
        return whole_percent(self.counts[size], self.samples) >= level


def whole_percent(counts: np.ndarray, samples: int) -> np.ndarray:
    """Chance in whole percent, rounded down, but at least 1 where a sample came."""
    percent = counts.astype(np.uint32) * 100 // samples
    return np.maximum(percent, counts > 0).astype(np.uint8)


def thread_count(releases: int, cells: int) -> int:
    """Threads that the CPUs, the work and the memory allow."""
    room = THREAD_MEMORY // (_BYTES_PER_CELL * cells)
    return max(1, min(cpu_limit(), releases, room))


def chance_maps(
    grid: Grid,
    channels: Channels,
    releases: Sequence[Release],
    coefficients: tuple[float, float],
    factors: np.ndarray,
    *,
    sea: float = 0.0,
    diagonal: Diagonal = "corrected",
    level_step: float = 1.0,
    threads: int | None = None,
    on_sample: Callable[[int, int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> ChanceMaps:
    """Run every release with every row of ``factors``, which multiply c1 and c2.

    ``on_sample`` receives the numbers of finished and of all lahars, twice a second.
    The number of threads does not change the result.

    Raises:
        RunCancelled: When ``should_cancel`` says so.
    """
    shape = channels.dem.shape
    scaled = [(float(a), float(b)) for a, b in factors * np.asarray(coefficients)]
    total = len(releases) * len(scaled)
    best = {s: np.zeros(shape, np.uint16) for s in sorted({r.size for r in releases})}
    lock, stop, own = Lock(), Event(), local()
    done = 0

    def run(release: Release) -> float:
        nonlocal done
        if not hasattr(own, "count"):
            own.count = np.zeros(channels.dem.size, np.uint16)
            own.scratch = np.zeros(shape, bool)
        count: np.ndarray = own.count
        j, i = release.start.cell
        touched, cut = [], 0
        for pair in scaled:
            if stop.is_set():
                return 0.0
            zone = inundate(
                channels.dem,
                channels.drainage.flow,
                (grid.ny - 1 - j, i),
                release.volume,
                pair,
                grid.dx,
                sea=sea,
                diagonal=diagonal,
                level_step=level_step,
                scratch=own.scratch,
            )
            before = count[zone.cells]
            touched.append(zone.cells[before == 0])
            count[zone.cells] = before + 1
            cut += not zone.complete
            with lock:
                done += 1
        cells = np.concatenate(touched)
        with lock:
            top = best[release.size].ravel()
            top[cells] = np.maximum(top[cells], count[cells])
        count[cells] = 0
        return cut / len(scaled)

    threads = threads or thread_count(len(releases), channels.dem.size)
    with ThreadPoolExecutor(threads) as pool:
        try:
            jobs = [pool.submit(run, release) for release in releases]
            waiting = set(jobs)
            while waiting:
                finished, waiting = wait(waiting, _POLL_S, FIRST_EXCEPTION)
                for job in finished:
                    job.result()  # raises what stopped it
                if should_cancel is not None and should_cancel():
                    raise RunCancelled("cancelled")
                if on_sample is not None and done:
                    on_sample(done, total)
        finally:
            stop.set()
    return ChanceMaps(
        len(scaled),
        {size: top[::-1] for size, top in best.items()},
        [job.result() for job in jobs],
    )
