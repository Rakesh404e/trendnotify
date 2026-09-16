"""Durable background worker daemon executing persisted tasks with concurrency protection."""

from __future__ import annotations

from datetime import datetime
import logging
import signal
import time
from typing import Any
from uuid import uuid4

from orchestrator.core.task import Task, TaskStatus

logger = logging.getLogger(__name__)


class WorkerDaemon:
    """Durable single-node worker daemon recovering and executing tasks with SQLite locking."""

    def __init__(
        self,
        orchestrator: Any,
        worker_id: str | None = None,
        poll_interval: float = 0.5,
        lock_timeout: float = 300.0,
    ) -> None:
        self.orchestrator = orchestrator
        self.worker_id = worker_id or f"worker-{uuid4().hex[:8]}"
        self.poll_interval = poll_interval
        self.lock_timeout = lock_timeout
        self._running = False
        self._shutdown_requested = False

    def setup_signal_handlers(self) -> None:
        try:
            signal.signal(signal.SIGINT, self._handle_signal)
            signal.signal(signal.SIGTERM, self._handle_signal)
        except Exception:
            pass

    def _handle_signal(self, signum: int, frame: Any) -> None:
        logger.info("WorkerDaemon %s received signal %s, initiating graceful drain...", self.worker_id, signum)
        self._shutdown_requested = True
        self._running = False

    def start(self) -> None:
        self._running = True
        self.setup_signal_handlers()

        if hasattr(self.orchestrator, "recover_state"):
            recovered = self.orchestrator.recover_state()
            logger.info("WorkerDaemon %s recovered %d unfinished tasks on startup", self.worker_id, len(recovered))

    def stop(self) -> None:
        logger.info("Stopping WorkerDaemon %s", self.worker_id)
        self._running = False

    def step(self) -> Task | None:
        """Single polling and execution step with atomic lock acquisition."""
        repo = getattr(self.orchestrator, "task_repo", None) or getattr(self.orchestrator, "tasks", None)
        if not repo:
            return self.orchestrator.dispatch_next() if hasattr(self.orchestrator, "dispatch_next") else None

        unfinished = repo.get_unfinished_tasks()
        for task in unfinished:
            if task.status not in (TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.RETRYING):
                continue

            if task.dependencies:
                deps_met = True
                for dep_id in task.dependencies:
                    dep_task = repo.get_task(dep_id)
                    if not dep_task or dep_task.status != TaskStatus.SUCCEEDED:
                        deps_met = False
                        break
                if not deps_met:
                    continue

            if not repo.acquire_task_lock(task.task_id, self.worker_id, timeout_seconds=self.lock_timeout):
                continue

            try:
                if hasattr(self.orchestrator, "queue"):
                    tasks_dict = getattr(self.orchestrator, "_tasks", {})
                    if task.task_id not in tasks_dict:
                        self.orchestrator._tasks[task.task_id] = task
                        self.orchestrator.queue.enqueue(task)

                dispatched = self.orchestrator.dispatch_next() if hasattr(self.orchestrator, "dispatch_next") else None
                return dispatched
            finally:
                repo.release_task_lock(task.task_id, self.worker_id)

        return None

    def run_until_empty(self, max_steps: int = 100) -> int:
        """Run tasks until no executable tasks remain."""
        steps = 0
        while steps < max_steps and not self._shutdown_requested:
            executed = self.step()
            if executed is None:
                break
            steps += 1
        return steps

    def run_continuous(self, stop_event: Any = None, idle_sleep: float | None = None) -> None:
        """Continuously polls and executes tasks until stopped."""
        self.start()
        sleep_sec = idle_sleep if idle_sleep is not None else self.poll_interval
        while self._running and not self._shutdown_requested:
            if stop_event is not None and stop_event.is_set():
                break
            try:
                task = self.step()
                if task is None:
                    time.sleep(sleep_sec)
            except Exception as err:
                logger.error("WorkerDaemon %s step error: %s", self.worker_id, err)
                time.sleep(sleep_sec)
        self._running = False
