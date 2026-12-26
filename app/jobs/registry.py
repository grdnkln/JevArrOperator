"""Workflow registry. New jobs register here without changing the runner."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.jobs.context import JobContext


@dataclass(frozen=True)
class Workflow:
    id: str
    title: str
    description: str
    run: Callable[[JobContext], dict]


def _load() -> dict[str, Workflow]:
    from app.workflows.assess_queue import run as assess_queue

    items = [
        Workflow(
            id="assess_queue",
            title="Assess activity queue",
            description=(
                "Inspect Sonarr and Radarr downloads waiting to import. "
                "Import good files, or blocklist and search again when the download is wrong."
            ),
            run=assess_queue,
        )
    ]
    return {item.id: item for item in items}


WORKFLOWS = None


def list_workflows() -> list[dict]:
    registry = _registry()
    return [
        {"id": item.id, "title": item.title, "description": item.description}
        for item in registry.values()
    ]


def get_workflow(workflow_id: str) -> Workflow:
    registry = _registry()
    if workflow_id not in registry:
        raise KeyError(workflow_id)
    return registry[workflow_id]


def _registry() -> dict[str, Workflow]:
    global WORKFLOWS
    if WORKFLOWS is None:
        WORKFLOWS = _load()
    return WORKFLOWS
