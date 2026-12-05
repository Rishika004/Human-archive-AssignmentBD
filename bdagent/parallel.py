"""Run per-business work on several threads. The work is mostly waiting on websites and APIs."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Iterable, TypeVar

T = TypeVar("T")
R = TypeVar("R")


def run_parallel(fn: Callable[[T], R], items: Iterable[T], workers: int) -> list[R]:
    """Call fn on every item, up to `workers` at a time; results in input order.

    On the first error, items not yet started are skipped, the running ones finish (their work is
    saved, so a resume skips them) and the error is raised.
    """
    items = list(items)
    if workers <= 1 or len(items) <= 1:
        return [fn(x) for x in items]
    results: list = [None] * len(items)
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        futures = {pool.submit(fn, x): i for i, x in enumerate(items)}
        for f in as_completed(futures):
            exc = f.exception()
            if exc is not None:
                pool.shutdown(wait=True, cancel_futures=True)
                raise exc
            results[futures[f]] = f.result()
    finally:
        pool.shutdown(wait=True)
    return results
