"""Adaptive polling scheduler with bounded exponential backoff and recovery."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import time
from typing import Mapping

logger = logging.getLogger(__name__)


@dataclass
class SourceScheduleState:
    source_name: str
    configured_interval: float
    current_interval: float
    min_interval: float = 30.0
    max_interval: float = 3600.0
    backoff_factor: float = 1.5
    recovery_factor: float = 0.8
    last_polled_at: float | None = None
    consecutive_empty: int = 0
    consecutive_errors: int = 0
    last_error: str | None = None
    status: str = "active"

    def should_poll(self, now: float | None = None) -> bool:
        t = now if now is not None else time.time()
        if self.last_polled_at is None:
            return True
        return (t - self.last_polled_at) >= self.current_interval

    def record_success(self, new_items_count: int, now: float | None = None) -> None:
        t = now if now is not None else time.time()
        self.last_polled_at = t
        self.last_error = None
        if new_items_count > 0:
            self.consecutive_empty = 0
            self.consecutive_errors = 0
            self.status = "active"
            self.current_interval = max(self.min_interval, self.current_interval * self.recovery_factor)
        else:
            self.consecutive_empty += 1
            if self.consecutive_empty >= 2:
                self.status = "backoff"
                self.current_interval = min(self.max_interval, self.current_interval * self.backoff_factor)

    def record_failure(self, error: str, now: float | None = None) -> None:
        t = now if now is not None else time.time()
        self.last_polled_at = t
        self.last_error = error
        self.consecutive_errors += 1
        self.status = "failing"
        self.current_interval = min(self.max_interval, self.current_interval * self.backoff_factor)

    def to_dict(self) -> dict[str, object]:
        return {
            "source_name": self.source_name,
            "configured_interval": self.configured_interval,
            "current_interval": round(self.current_interval, 2),
            "min_interval": self.min_interval,
            "max_interval": self.max_interval,
            "last_polled_at": self.last_polled_at,
            "consecutive_empty": self.consecutive_empty,
            "consecutive_errors": self.consecutive_errors,
            "last_error": self.last_error,
            "status": self.status,
        }


class AdaptiveSourceScheduler:
    """Coordinates adaptive polling schedules and source-level backoff."""

    def __init__(
        self,
        default_min_interval: float = 30.0,
        default_max_interval: float = 3600.0,
        backoff_factor: float = 1.5,
        recovery_factor: float = 0.8,
    ) -> None:
        self.default_min_interval = default_min_interval
        self.default_max_interval = default_max_interval
        self.backoff_factor = backoff_factor
        self.recovery_factor = recovery_factor
        self._states: dict[str, SourceScheduleState] = {}

    def register_source(
        self,
        source_name: str,
        configured_interval: float,
        min_interval: float | None = None,
        max_interval: float | None = None,
    ) -> SourceScheduleState:
        min_int = min_interval or self.default_min_interval
        max_int = max_interval or self.default_max_interval
        init_int = max(min_int, min(configured_interval, max_int))
        state = SourceScheduleState(
            source_name=source_name,
            configured_interval=configured_interval,
            current_interval=init_int,
            min_interval=min_int,
            max_interval=max_int,
            backoff_factor=self.backoff_factor,
            recovery_factor=self.recovery_factor,
        )
        self._states[source_name] = state
        return state

    def get_state(self, source_name: str) -> SourceScheduleState | None:
        return self._states.get(source_name)

    def should_poll(self, source_name: str, now: float | None = None) -> bool:
        state = self._states.get(source_name)
        if state is None:
            return True
        return state.should_poll(now)

    def record_success(self, source_name: str, new_items_count: int, now: float | None = None) -> None:
        state = self._states.get(source_name)
        if state:
            state.record_success(new_items_count, now)

    def record_failure(self, source_name: str, error: str, now: float | None = None) -> None:
        state = self._states.get(source_name)
        if state:
            state.record_failure(error, now)

    def get_all_states(self) -> Mapping[str, dict[str, object]]:
        return {name: state.to_dict() for name, state in self._states.items()}
