"""Shared runtime context passed into every workflow."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.arr.radarr import Radarr
from app.arr.sonarr import Sonarr
from app.config import Settings
from app.db import Store
from app.events import EventBus, JobLog
from app.jev.client import JevClient


@dataclass
class JobContext:
    settings: Settings
    store: Store
    bus: EventBus
    sonarr: Sonarr
    radarr: Radarr
    jev: JevClient
    log: JobLog
    job_id: int
    dry_run: bool = False
    cancelled: bool = False
    counts: dict = field(default_factory=lambda: {
        "import": 0, "reject": 0, "leave": 0, "error": 0, "seen": 0,
    })

    def check_cancel(self) -> None:
        if self.cancelled:
            raise RuntimeError("job cancelled")
