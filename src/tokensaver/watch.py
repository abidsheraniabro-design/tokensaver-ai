"""A tiny polling watcher (no extra dependencies, no platform assumptions)."""

from __future__ import annotations

import time
from typing import Any, Callable

from .engine import Engine


def watch(
    engine: Engine,
    interval: float = 2.0,
    on_cycle: Callable[[dict[str, Any]], None] | None = None,
    max_cycles: int | None = None,
) -> int:
    """Re-index on a fixed interval until interrupted.

    The indexer already skips unchanged files by content hash, so a cycle is
    cheap when nothing changed and only reparses what did. Returns the number
    of completed cycles.
    """
    interval = max(0.2, float(interval))
    cycles = 0
    while max_cycles is None or cycles < max_cycles:
        stats = engine.index()
        cycles += 1
        if on_cycle is not None:
            on_cycle(stats)
        if max_cycles is not None and cycles >= max_cycles:
            break
        time.sleep(interval)
    return cycles
