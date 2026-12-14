from collections import deque
from typing import Generic, TypeVar

T = TypeVar("T")


class BoundedBatchBuffer(Generic[T]):
    """Fixed-capacity FIFO buffer to retain telemetry batches during transient outages."""

    def __init__(self, max_batches: int = 20) -> None:
        self._max_batches = max(1, max_batches)
        self._queue: deque[T] = deque(maxlen=self._max_batches)

    def push(self, item: T) -> None:
        self._queue.append(item)

    def peek_all(self) -> list[T]:
        return list(self._queue)

    def pop_left(self) -> T | None:
        return self._queue.popleft() if self._queue else None

    def __len__(self) -> int:
        return len(self._queue)
