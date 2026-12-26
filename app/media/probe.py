"""Local ffprobe/ffmpeg inventory of download files."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from app.media.heuristics import SUB_EXT, VIDEO_EXT, is_video


def list_download_files(output_path: str) -> list[dict]:
    """Return files under an Arr output path. Each item has name (relative) and size."""
    if not output_path:
        return []
    root = Path(output_path)
    files = []
    if root.is_file():
        files.append({"name": root.name, "path": str(root), "size": root.stat().st_size})
        parent = root.parent
        for sibling in parent.iterdir() if parent.is_dir() else []:
            if sibling.is_file() and sibling != root:
                files.append({
                    "name": sibling.name,
                    "path": str(sibling),
                    "size": sibling.stat().st_size,
                })
        return files
    if not root.is_dir():
        return []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        files.append({"name": rel, "path": str(path), "size": path.stat().st_size})
    return files


def _dialogue_lines(text: str) -> list[str]:
    kept = []
    for line in text.splitlines():
        if line.startswith("Dialogue:"):
            parts = line.split(",", 9)
            line = parts[-1] if len(parts) >= 10 else ""
        line = re.sub(r"\{[^}]*\}", "", line)
        line = re.sub(r"<[^>]+>", "", line).replace("\\N", " ").strip()
        if not line or line.isdigit() or "-->" in line:
            continue
        kept.append(line[:180])
    return kept


def _lines_of(text: str, limit: int = 30) -> str:
    return "\n".join(_dialogue_lines(text)[:limit])


def _tail_lines(text: str, limit: int = 20) -> str:
    return "\n".join(_dialogue_lines(text)[-limit:])


def _ffmpeg_subs(path: str, index: int, extra: list[str]) -> str:
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", *extra, "-i", path, "-map", f"0:{index}", "-f", "srt", "pipe:1"],
        capture_output=True,
        timeout=120,
    )
    return proc.stdout.decode("utf-8", "replace")


def _sample_embedded(path: str, index: int) -> str:
    return _lines_of(_ffmpeg_subs(path, index, ["-t", "240"]))


def _sample_embedded_ending(path: str, index: int) -> str:
    try:
        return _tail_lines(_ffmpeg_subs(path, index, ["-sseof", "-240"]))
    except Exception:
        return ""


def probe_one(path: str) -> dict:
    row = {
        "path": path, "ok": False, "error": "", "duration": 0, "width": 0, "height": 0,
        "video_codec": "", "has_video": False, "audio": [], "subs": [],
        "subtitle_text": "", "subtitle_ending": "",
    }
    if not os.path.exists(path):
        row["error"] = "missing"
        return row
    ext = os.path.splitext(path)[1].lower()
    if ext in SUB_EXT:
        try:
            with open(path, errors="replace") as handle:
                raw = handle.read(20000)
        except OSError as exc:
            row["error"] = str(exc)
            return row
        row["ok"] = True
        row["subtitle_text"] = _lines_of(raw)
        row["subtitle_ending"] = _tail_lines(raw)
        return row
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
            capture_output=True, text=True, timeout=90,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        row["error"] = str(exc)
        return row
    if proc.returncode != 0 or not proc.stdout.strip():
        row["error"] = (proc.stderr or "unreadable").strip()[:200]
        return row
    try:
        doc = json.loads(proc.stdout)
    except json.JSONDecodeError:
        row["error"] = "unreadable"
        return row
    streams = doc.get("streams") or []
    fmt = doc.get("format") or {}
    video = next(
        (
            stream for stream in streams
            if stream.get("codec_type") == "video"
            and (stream.get("codec_name") or "") not in ("mjpeg", "png")
        ),
        None,
    )
    if video is None:
        video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    row["ok"] = True
    row["has_video"] = video is not None
    if video:
        row["video_codec"] = video.get("codec_name") or ""
        row["width"] = int(video.get("width") or 0)
        row["height"] = int(video.get("height") or 0)
    raw_duration = (fmt.get("duration") if fmt else None) or (video.get("duration") if video else None) or 0
    try:
        row["duration"] = float(raw_duration)
    except (TypeError, ValueError):
        row["duration"] = 0
    for stream in streams:
        kind = stream.get("codec_type")
        if kind not in ("audio", "subtitle"):
            continue
        lang = ((stream.get("tags") or {}).get("language") or "").strip().lower()
        (row["audio"] if kind == "audio" else row["subs"]).append(lang)
    # Always sample subtitle text. Mapping uses the words to identify the
    # episode; language tags alone are not enough context for that.
    if row["has_video"]:
        sub = next((stream for stream in streams if stream.get("codec_type") == "subtitle"), None)
        if sub is not None and sub.get("index") is not None:
            try:
                row["subtitle_text"] = _sample_embedded(path, sub["index"])
                row["subtitle_ending"] = _sample_embedded_ending(path, sub["index"])
            except Exception:
                row["subtitle_text"] = row.get("subtitle_text") or ""
                row["subtitle_ending"] = row.get("subtitle_ending") or ""
    return row


def probe_inventory(paths: list[str]) -> list[dict]:
    return [probe_one(path) for path in paths if path]


def video_files(files: list[dict]) -> list[dict]:
    return [item for item in files if is_video(item.get("name") or item.get("path") or "")]
