"""JevArrOperator HTTP API and admin UI."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.arr.client import ArrError
from app.arr.radarr import Radarr
from app.arr.sonarr import Sonarr
from app.config import load_settings
from app.db import Store
from app.events import EventBus
from app.jobs.registry import list_workflows
from app.jobs.runner import BusyError, JobRunner
from app.jobs.scheduler import Scheduler
from app.workflows.queue import waiting_counts

WEB = Path(__file__).resolve().parent / "web"
settings = load_settings()
settings.config_dir.mkdir(parents=True, exist_ok=True)
store = Store(settings.db_path)
bus = EventBus(store)
runner = JobRunner(settings, store, bus)
scheduler = Scheduler(settings.scheduler_enabled)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    bus.bind_loop(asyncio.get_running_loop())
    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(title="JevArrOperator", lifespan=lifespan)


class StartJob(BaseModel):
    workflow_id: str = "assess_queue"
    dry_run: bool = False


def _health() -> dict:
    sonarr = Sonarr(settings.sonarr_url, settings.sonarr_api_key)
    radarr = Radarr(settings.radarr_url, settings.radarr_api_key)
    health = {
        "sonarr": {"ok": False, "configured": sonarr.configured, "url": settings.sonarr_url},
        "radarr": {"ok": False, "configured": radarr.configured, "url": settings.radarr_url},
        "jev": {"ok": bool(settings.jev_api_key), "configured": bool(settings.jev_api_key)},
    }
    if sonarr.configured:
        try:
            health["sonarr"].update(sonarr.ping())
        except Exception as exc:
            health["sonarr"]["error"] = str(exc)
    if radarr.configured:
        try:
            health["radarr"].update(radarr.ping())
        except Exception as extra:
            health["radarr"]["error"] = str(extra)
    queue = {"sonarr": None, "radarr": None, "total": None, "error": None}
    try:
        sonarr_q = sonarr.queue() if sonarr.configured else []
        radarr_q = radarr.queue() if radarr.configured else []
        queue.update(waiting_counts(sonarr_q, radarr_q))
    except ArrError as exc:
        queue["error"] = str(exc)
    except Exception as exc:
        queue["error"] = str(exc)
    return {"health": health, "queue": queue}


@app.get("/health")
def healthcheck():
    return {"ok": True, "service": "jevarroperator"}


@app.get("/api/status")
def status():
    current = store.current_job()
    last = store.last_job()
    payload = _health()
    payload.update({
        "state": "running" if runner.running else "idle",
        "current_job": current,
        "last_job": last,
        "workflows": list_workflows(),
        "scheduler_enabled": settings.scheduler_enabled,
    })
    return payload


@app.get("/api/workflows")
def workflows():
    return list_workflows()


@app.post("/api/jobs")
def start_job(body: StartJob):
    try:
        job = runner.start(body.workflow_id, dry_run=body.dry_run)
    except KeyError:
        raise HTTPException(404, f"unknown workflow {body.workflow_id}")
    except BusyError as exc:
        raise HTTPException(409, str(exc))
    return job


@app.get("/api/jobs")
def jobs(limit: int = 50):
    return store.jobs(limit=limit)


@app.get("/api/jobs/{job_id}")
def job_detail(job_id: int):
    job = store.job(job_id)
    if not job:
        raise HTTPException(404, "job not found")
    job["actions"] = store.actions_for_job(job_id)
    job["events"] = store.events_for_job(job_id)
    return job


@app.get("/api/actions/{action_id}")
def action_detail(action_id: int):
    action = store.action(action_id)
    if not action:
        raise HTTPException(404, "action not found")
    action["events"] = store.events_for_action(action_id)
    return action


@app.get("/api/jobs/{job_id}/events")
def job_events(job_id: int, after_id: int = 0):
    if not store.job(job_id):
        raise HTTPException(404, "job not found")
    return store.events_for_job(job_id, after_id=after_id)


@app.get("/api/stream")
async def stream():
    queue = bus.subscribe()

    async def generate():
        try:
            yield f"data: {json.dumps({'type': 'hello'})}\n\n"
            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"data: {json.dumps(payload, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield "data: {\"type\":\"ping\"}\n\n"
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


app.mount("/static", StaticFiles(directory=WEB), name="static")
