"""Queue filtering and grouping for waiting-to-import downloads."""

from __future__ import annotations

WAITING_STATES = {"importPending", "importBlocked"}


def is_waiting(item: dict) -> bool:
    state = (item.get("trackedDownloadState") or "").strip()
    return state in WAITING_STATES


def group_key(item: dict) -> str:
    download_id = (item.get("downloadId") or "").strip()
    if download_id:
        return download_id
    output = (item.get("outputPath") or "").strip()
    if output:
        return f"path:{output}"
    return f"id:{item.get('id')}"


def group_waiting(records: list[dict], arr: str) -> list[dict]:
    groups: dict[str, dict] = {}
    order = []
    for item in records:
        if not is_waiting(item):
            continue
        key = group_key(item)
        if key not in groups:
            order.append(key)
            groups[key] = {
                "arr": arr,
                "download_id": (item.get("downloadId") or "").strip(),
                "output_path": (item.get("outputPath") or "").strip(),
                "title": item.get("title") or "",
                "protocol": item.get("protocol") or "",
                "download_client": item.get("downloadClient") or "",
                "items": [],
            }
        group = groups[key]
        group["items"].append(item)
        if not group["output_path"] and item.get("outputPath"):
            group["output_path"] = item.get("outputPath")
        if not group["title"] and item.get("title"):
            group["title"] = item.get("title")
    return [groups[key] for key in order]


def leftover_waiting(records: list[dict], group: dict) -> list[dict]:
    """Waiting queue rows that still belong to this download after an import."""
    download_id = (group.get("download_id") or "").strip()
    output = (group.get("output_path") or "").strip()
    leftover = []
    for item in records:
        if not is_waiting(item):
            continue
        item_download = (item.get("downloadId") or "").strip()
        item_output = (item.get("outputPath") or "").strip()
        if download_id and item_download == download_id:
            leftover.append(item)
        elif not download_id and output and item_output == output:
            leftover.append(item)
    return leftover


def queue_status_messages(items: list[dict]) -> list[str]:
    messages = []
    for item in items:
        for block in item.get("statusMessages") or []:
            for message in block.get("messages") or []:
                if message and message not in messages:
                    messages.append(message)
        error = (item.get("errorMessage") or "").strip()
        if error and error not in messages:
            messages.append(error)
    return messages


def waiting_counts(sonarr_records: list[dict], radarr_records: list[dict]) -> dict:
    sonarr = group_waiting(sonarr_records, "sonarr")
    radarr = group_waiting(radarr_records, "radarr")
    return {
        "sonarr": len(sonarr),
        "radarr": len(radarr),
        "total": len(sonarr) + len(radarr),
    }
