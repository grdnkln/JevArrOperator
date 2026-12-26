"""Manual job runner. One workflow runs at a time."""

from __future__ import annotations

import threading
import traceback

from app.arr.radarr import Radarr
from app.arr.sonarr import Sonarr
from app.config import Settings
from app.db import Store
from app.events import EventBus, JobLog
from app.jev.client import JevClient
from app.jobs.context import JobContext
from app.jobs.registry import get_workflow


class BusyError(RuntimeError):
    pass


class JobRunner:
    def __init__(self, settings: Settings, store: Store, bus: EventBus):
        self.settings = settings
        self.store = store
        self.bus = bus
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._current: JobContext | None = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self, workflow_id: str, dry_run: bool = False) -> dict:
        workflow = get_workflow(workflow_id)
        with self._lock:
            if self.running:
                raise BusyError("A job is already running")
            job_id = self.store.create_job(workflow.id, workflow.title, dry_run)
            log = JobLog(self.bus, job_id)
            ctx = JobContext(
                settings=self.settings,
                store=self.store,
                bus=self.bus,
                sonarr=Sonarr(self.settings.sonarr_url, self.settings.sonarr_api_key),
                radarr=Radarr(self.settings.radarr_url, self.settings.radarr_api_key),
                jev=JevClient(self.settings.jev_api_key, log=log),
                log=log,
                job_id=job_id,
                dry_run=dry_run,
            )
            self._current = ctx
            self.bus.publish({"type": "job", "job": self.store.job(job_id)})
            log.info(
                f"Started {workflow.title}" + (" (dry run)" if dry_run else ""),
                {"workflow_id": workflow.id, "dry_run": dry_run},
            )
            thread = threading.Thread(
                target=self._run, args=(workflow, ctx), name=f"job-{job_id}", daemon=True
            )
            self._thread = thread
            thread.start()
            return self.store.job(job_id)

    def _run(self, workflow, ctx: JobContext) -> None:
        status = "completed"
        error = None
        summary = {}
        try:
            summary = workflow.run(ctx) or {}
            summary.setdefault("counts", ctx.counts)
        except Exception as exc:
            status = "failed"
            error = str(exc)
            ctx.log.error(f"Job failed: {exc}", {"traceback": traceback.format_exc()})
            summary = {"counts": ctx.counts, "error": error}
        self.store.finish_job(ctx.job_id, status, summary, error)
        job = self.store.job(ctx.job_id)
        ctx.log.info(f"Job {status}", summary)
        self.bus.publish({"type": "job", "job": job})
        with self._lock:
            self._current = None
