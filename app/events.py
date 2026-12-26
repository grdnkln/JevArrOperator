"""Live event fan-out for the admin UI, backed by the SQLite store."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from app.db import Store


class EventBus:
    def __init__(self, store: Store):
        self.store = store
        self._subscribers: list[asyncio.Queue] = []
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=500)
        with self._lock:
            self._subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            if queue in self._subscribers:
                self._subscribers.remove(queue)

    def publish(self, payload: dict) -> None:
        with self._lock:
            subscribers = list(self._subscribers)
        loop = self._loop
        if loop is None:
            return
        for queue in subscribers:
            loop.call_soon_threadsafe(self._put, queue, payload)

    @staticmethod
    def _put(queue: asyncio.Queue, payload: dict) -> None:
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    def emit(
        self,
        message: str,
        *,
        job_id: int | None = None,
        action_id: int | None = None,
        level: str = "info",
        detail: Any = None,
        kind: str = "event",
    ) -> dict:
        event = self.store.add_event(
            message, job_id=job_id, action_id=action_id, level=level, detail=detail
        )
        self.publish({"type": kind, "event": event})
        return event


class JobLog:
    """Structured logger bound to one job, and optionally one action."""

    def __init__(self, bus: EventBus, job_id: int, action_id: int | None = None):
        self.bus = bus
        self.job_id = job_id
        self.action_id = action_id

    def bind(self, action_id: int) -> "JobLog":
        return JobLog(self.bus, self.job_id, action_id)

    def info(self, message: str, detail: Any = None) -> None:
        self.bus.emit(message, job_id=self.job_id, action_id=self.action_id, detail=detail)

    def warn(self, message: str, detail: Any = None) -> None:
        self.bus.emit(
            message, job_id=self.job_id, action_id=self.action_id, level="warn", detail=detail
        )

    def error(self, message: str, detail: Any = None) -> None:
        self.bus.emit(
            message, job_id=self.job_id, action_id=self.action_id, level="error", detail=detail
        )

    def jev(self, message: str, detail: Any = None) -> None:
        self.bus.emit(
            message,
            job_id=self.job_id,
            action_id=self.action_id,
            level="jev",
            detail=detail,
        )
