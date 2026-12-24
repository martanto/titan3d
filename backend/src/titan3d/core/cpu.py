"""How many CPUs a run may use.

Two CPUs always stay free for the system and the web server.
"""

import os
from contextlib import contextmanager
from collections.abc import Generator


RESERVED_CPUS = 2


def cpu_total() -> int:
    """Logical CPUs available to this process."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0)) or 1
    return os.cpu_count() or 1


def cpu_limit() -> int:
    """Largest number of CPUs one run may use."""
    return max(1, cpu_total() - RESERVED_CPUS)


def resolve_jobs(n_jobs: int | None) -> int:
    """CPUs for a run; ``None`` means as many as allowed.

    Raises:
        ValueError: If ``n_jobs`` is outside the range of this computer.
    """
    limit = cpu_limit()
    if n_jobs is None:
        return limit
    if not 1 <= n_jobs <= limit:
        allowed = "must be 1" if limit == 1 else f"must be from 1 to {limit}"
        raise ValueError(
            f"n_jobs {allowed} on this computer, which has {cpu_total()} CPUs"
        )
    return n_jobs


@contextmanager
def limit_threads(n_jobs: int) -> Generator[int]:
    """Run Numba's parallel kernels on ``n_jobs`` threads inside the block.

    Yields the number in effect, which ``NUMBA_NUM_THREADS`` can lower.
    """
    import numba

    previous = numba.get_num_threads()
    launched: int = numba.config.NUMBA_NUM_THREADS  # ty: ignore[missing-attribute]
    numba.set_num_threads(min(n_jobs, launched))
    try:
        yield numba.get_num_threads()
    finally:
        numba.set_num_threads(previous)
