"""Queue abstraction for task scheduling."""

from __future__ import annotations

from collections import deque
from typing import Protocol

from orchestrator.core.task import Task


class TaskQueue(Protocol):
    def enqueue(self, task: Task) -> None: ...
    def dequeue(self) -> Task | None: ...
    def size(self) -> int: ...


class InMemoryTaskQueue:
    def __init__(self) -> None:
        self._tasks: deque[Task] = deque()

    def enqueue(self, task: Task) -> None:
        self._tasks.append(task)

    def dequeue(self) -> Task | None:
        return self._tasks.popleft() if self._tasks else None

    def peek(self) -> Task | None:
        return self._tasks[0] if self._tasks else None

    def size(self) -> int:
        return len(self._tasks)

    def is_empty(self) -> bool:
        return len(self._tasks) == 0

    def clear(self) -> None:
        self._tasks.clear()
