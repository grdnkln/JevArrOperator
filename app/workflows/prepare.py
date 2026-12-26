"""Probe a waiting download and apply mechanical content checks."""

from __future__ import annotations

import os
from pathlib import Path

from app.media.heuristics import danger_name, is_video, name_facts, sample_names
from app.media.probe import list_download_files, probe_inventory


def resolve_output_path(output_path: str, data_root: Path) -> str:
    if not output_path:
        return ""
    if os.path.exists(output_path):
        return output_path
    # Arr may report a host path; the container always sees /data.
    marker = "/data/"
    if marker in output_path.replace("\\", "/"):
        tail = output_path.replace("\\", "/").split(marker, 1)[1]
        candidate = str(data_root / tail)
        if os.path.exists(candidate):
            return candidate
    return output_path


def inventory_for_group(output_path: str, candidates: list[dict], data_root: Path) -> list[dict]:
    resolved = resolve_output_path(output_path, data_root)
    files = list_download_files(resolved)
    if files:
        return files
    out = []
    for item in candidates:
        path = item.get("path") or ""
        if not path:
            continue
        mapped = resolve_output_path(path, data_root)
        if os.path.exists(mapped):
            out.append({
                "name": item.get("relativePath") or item.get("name") or os.path.basename(mapped),
                "path": mapped,
                "size": item.get("size") or os.path.getsize(mapped),
            })
    return out


def prepare_videos(files: list[dict]) -> tuple[list[dict] | None, list[str], str, str]:
    """Probe every video.

    Returns (videos, other_names, problem, disposition).
    disposition is reject, leave, or ok.
    """
    danger = [item["name"] for item in files if danger_name(item["name"])]
    if danger:
        return None, [], f"executable {os.path.basename(danger[0])}", "reject"
    videos = []
    others = []
    for item in files:
        rel = item["name"]
        if is_video(rel):
            videos.append({
                "name": rel,
                "path": item["path"],
                "base": os.path.basename(rel.replace("\\", "/")),
                "folder": os.path.dirname(rel.replace("\\", "/")),
                "folder_path": os.path.dirname(item["path"]),
                "size": item.get("size") or 0,
                "facts": name_facts(rel),
            })
        else:
            others.append(rel)
    if not videos:
        return None, others, "no video files", "reject"
    missing = [video["base"] for video in videos if not os.path.exists(video["path"])]
    if missing:
        return None, others, f"download path missing {missing[0]}", "leave"
    probed = probe_inventory([video["path"] for video in videos])
    if len(probed) != len(videos):
        return None, others, "probe returned the wrong number of files", "leave"
    bad = []
    for video, row in zip(videos, probed):
        video["probe"] = row
        if not row.get("ok"):
            if row.get("error") == "missing":
                return None, others, f"download path missing {video['base']}", "leave"
            bad.append(video["base"])
        elif not row.get("has_video"):
            bad.append(video["base"])
    if bad:
        # Unreadable because ffprobe itself failed to launch is leave; content failure is reject.
        unread = [video for video in videos if not (video.get("probe") or {}).get("ok")]
        if unread and all("ffprobe" in ((v.get("probe") or {}).get("error") or "") for v in unread):
            return None, others, f"probe failed: {unread[0]['probe'].get('error')}", "leave"
        return None, others, f"unreadable video {bad[0]}", "reject"
    samples = sample_names(videos)
    if samples:
        return None, others, f"sample {os.path.basename(samples[0])}", "reject"
    return videos, others, "", "ok"
