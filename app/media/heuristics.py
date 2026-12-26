"""Filename and mapping heuristics ported from the pvr fill scripts."""

from __future__ import annotations

import os
import re
from collections import Counter

VIDEO_EXT = (
    ".mkv", ".mp4", ".avi", ".m4v", ".ts", ".wmv", ".mov", ".mpg",
    ".mpeg", ".webm", ".flv", ".m2ts", ".divx", ".ogm",
)
DANGER_EXT = {
    ".exe", ".com", ".dll", ".ps1", ".pif", ".cpl", ".hta", ".js", ".jse",
    ".wsf", ".jar", ".scr", ".lnk", ".bat", ".cmd", ".msi", ".vbs",
}
SUB_EXT = {".srt", ".ass", ".ssa", ".vtt"}
ENG = {"en", "eng", "english"}
LANG_NAMES = {
    "en": "English", "eng": "English", "english": "English",
    "ja": "Japanese", "jpn": "Japanese", "japanese": "Japanese",
    "zh": "Chinese", "chi": "Chinese", "zho": "Chinese",
    "ko": "Korean", "kor": "Korean",
    "fr": "French", "fre": "French", "fra": "French",
    "de": "German", "ger": "German", "deu": "German",
    "es": "Spanish", "spa": "Spanish",
}
_NOT_GROUP = re.compile(
    r"^(web[- ]?dl|webrip|bluray|bdrip|dvdrip|hdtv|x26[45]|h\.?26[45]|aac|hevc|"
    r"10bits?|480p|720p|1080p|2160p|complete|dual[- ]?audio|flac|opus|mp4|mkv)$",
    re.I,
)
_CODE = re.compile(r"S(\d{1,3})\s*E\s*(\d{1,4})", re.I)
_WORDS = re.compile(r"\bSeason\s+(\d{1,3})\s+Episode\s+(\d{1,4})\b", re.I)
_BRACKET = re.compile(r"\[(\d{1,4})\]")
_GROUP_BRACKET = re.compile(r"\[([^\[\]]{2,40})\]")
_TRAIL = re.compile(r"[-.]([A-Za-z][A-Za-z0-9]{1,24})$")
_LAST = re.compile(r"([A-Za-z][A-Za-z0-9]{1,20})\W*$")
_RES = {480, 540, 576, 720, 1080, 2160}
WIDE_SERIES = 30
MAP_NOTE = (
    "A number in the filename is often production order, not the Sonarr number. "
    "A season token such as S01 is the release name, not proof that the file "
    "holds the whole season or two episodes. Match the episode by its title, "
    "including an alternate title in parentheses, and by the subtitle text. "
    "Compare the file duration with the episode runtime in the catalogue. "
    "skip if it is not an episode. multi only if this one file actually "
    "contains two episodes."
)


def duration_label(seconds) -> str:
    try:
        total = int(float(seconds or 0))
    except (TypeError, ValueError):
        total = 0
    minutes, secs = divmod(max(total, 0), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h{minutes:02d}m{secs:02d}s"
    return f"{minutes}m{secs:02d}s"


def ep_code(season: int, episode: int) -> str:
    return f"S{season:02d}E{episode:02d}"


def is_video(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in VIDEO_EXT


def danger_name(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in DANGER_EXT


def name_facts(rel: str) -> dict:
    base = os.path.basename(rel.replace("\\", "/"))
    stem = os.path.splitext(base)[0]
    codes = [f"S{int(a):02d}E{int(b):02d}" for a, b in _CODE.findall(base)]
    words = [f"S{int(a):02d}E{int(b):02d}" for a, b in _WORDS.findall(base)]
    brackets = [n for n in _BRACKET.findall(base) if int(n) not in _RES]
    title = stem
    match = _WORDS.search(stem) or _CODE.search(stem)
    if match:
        title = stem[match.end():].strip(" .-_")
    return {
        "codes": codes,
        "words": words,
        "brackets": brackets,
        "trailing_title": title,
    }


def quality_name(height: int, text: str) -> str:
    if height >= 1600:
        res = "2160p"
    elif height >= 900:
        res = "1080p"
    elif height >= 600:
        res = "720p"
    else:
        res = "480p"
    blob = (text or "").lower()
    if re.search(r"blu-?ray|bdrip|bdremux", blob):
        kind = "Bluray"
    elif "webrip" in blob or "web-rip" in blob:
        kind = "WEBRip"
    elif "hdtv" in blob:
        return "SDTV" if res == "480p" else f"HDTV-{res}"
    elif re.search(r"\bdvd", blob):
        return "DVD" if res == "480p" else f"WEBDL-{res}"
    else:
        kind = "WEBDL"
    return f"{kind}-{res}"


def _stem_key(name: str) -> str:
    stem = os.path.splitext(os.path.basename(name))[0].lower()
    stem = re.sub(r"\bsample\b", "", stem)
    return re.sub(r"[^a-z0-9]", "", stem)


def _same_title(left: str, right: str) -> bool:
    if len(left) < 8 or len(right) < 8:
        return False
    n = min(len(left), len(right))
    return left[:n] == right[:n]


def sample_names(videos: list[dict]) -> list[str]:
    """A file named sample, or a short clip beside a full episode of the same title."""
    hits = []
    by_folder: dict[str, list[dict]] = {}
    for video in videos:
        if re.search(r"\bsample\b", video["base"], re.I):
            hits.append(video["name"])
        by_folder.setdefault(video["folder"], []).append(video)
    for group in by_folder.values():
        long_keys = [
            _stem_key(v["base"])
            for v in group
            if ((v.get("probe") or {}).get("duration") or 0) >= 600
        ]
        for video in group:
            dur = (video.get("probe") or {}).get("duration") or 0
            if dur <= 0 or dur >= 90:
                continue
            key = _stem_key(video["base"])
            if len(key) < 8:
                continue
            if any(_same_title(key, other) for other in long_keys):
                hits.append(video["name"])
    return list(dict.fromkeys(hits))


def sibling_subs(rel: str, names: list[str]) -> list[str]:
    stem = os.path.splitext(rel)[0]
    folder = os.path.dirname(rel.replace("\\", "/"))
    out = []
    for name in names:
        path = name.replace("\\", "/")
        if os.path.dirname(path) != folder:
            continue
        if os.path.splitext(path)[1].lower() not in SUB_EXT:
            continue
        if os.path.splitext(path)[0].lower().startswith(stem.lower()):
            out.append(name)
    return out


def group_tokens(*texts: str) -> list[str]:
    found = []
    seen = set()
    texts = tuple(text for text in texts if text)
    for text in texts:
        stem = os.path.splitext(os.path.basename(str(text)))[0]
        pieces = [m.group(1).strip() for m in _GROUP_BRACKET.finditer(str(text))]
        trail = _TRAIL.search(stem)
        if trail:
            pieces.append(trail.group(1))
        if text is texts[0]:
            last = _LAST.search(stem)
            if last:
                pieces.append(last.group(1))
        for piece in pieces:
            key = piece.lower()
            if not piece or piece.isdigit() or key in seen or key == "none" or _NOT_GROUP.match(piece):
                continue
            seen.add(key)
            found.append(piece)
            if len(found) >= 40:
                return found
    return found


def file_group(episode_file: dict) -> str:
    return (
        episode_file.get("releaseGroup")
        or _guess_group(episode_file.get("sceneName"))
        or _guess_group(episode_file.get("relativePath"))
        or "(none)"
    )


def _guess_group(name: str | None) -> str | None:
    if not name:
        return None
    match = re.search(r"\[([^\]]+)\]|-([A-Za-z0-9]{2,})$", os.path.basename(name))
    if not match:
        return None
    grp = match.group(1) or match.group(2)
    if grp and re.fullmatch(r"\d{3,4}p|x26[45]|h\.?26[45]|web(-?dl)?|dl", grp, re.I):
        return None
    return grp


def catalogue(episodes: list[dict], files_by_id: dict) -> list[dict]:
    rows = []
    for episode in sorted(
        episodes, key=lambda e: (e.get("seasonNumber") or 0, e.get("episodeNumber") or 0)
    ):
        if episode.get("seasonNumber") is None:
            continue
        episode_file = files_by_id.get(episode.get("episodeFileId"))
        quality = ""
        group = ""
        if episode_file:
            quality = ((episode_file.get("quality") or {}).get("quality") or {}).get("name") or ""
            group = file_group(episode_file)
        rows.append({
            "id": episode.get("id"),
            "code": ep_code(episode["seasonNumber"], episode["episodeNumber"]),
            "season": episode["seasonNumber"],
            "episode": episode["episodeNumber"],
            "title": episode.get("title") or "",
            "air": (episode.get("airDate") or "")[:10],
            "absolute": episode.get("absoluteEpisodeNumber"),
            "runtime": episode.get("runtime"),
            "overview": (episode.get("overview") or "").strip(),
            "on_disk": bool(episode_file),
            "quality": quality,
            "group": group,
        })
    return rows


def catalogue_line(row: dict) -> str:
    disk = f"on disk {row['quality']} {row['group']}" if row["on_disk"] else "missing"
    runtime = f"{row['runtime']} min" if row.get("runtime") else "runtime unknown"
    overview = (row.get("overview") or "").replace("\n", " ").strip()
    if len(overview) > 180:
        overview = overview[:177] + "..."
    extra = f"  {overview}" if overview else ""
    return (
        f"{row['code']}  {row['title']}  {runtime}  absolute {row['absolute'] or '-'}  "
        f"{row['air'] or '-'}  {disk}{extra}"
    )


def library_tracks(episodes: list[dict], files_by_id: dict) -> list[dict]:
    rows = []
    for episode in episodes:
        episode_file = files_by_id.get(episode.get("episodeFileId"))
        if not episode_file:
            continue
        info = episode_file.get("mediaInfo") or {}
        rows.append({
            "code": ep_code(episode["seasonNumber"], episode["episodeNumber"]),
            "quality": ((episode_file.get("quality") or {}).get("quality") or {}).get("name") or "",
            "group": file_group(episode_file),
            "audio": (info.get("audioLanguages") or "").strip() or "unknown",
            "subtitles": (info.get("subtitles") or "").strip() or "unknown",
            "video": (info.get("videoCodec") or "").strip(),
        })
    return rows


def file_blurb(video: dict) -> str:
    facts = video["facts"]
    probe = video["probe"]
    duration = probe.get("duration") or 0
    opening = (probe.get("subtitle_text") or "").strip()
    ending = (probe.get("subtitle_ending") or "").strip()
    parts = [
        f"{video['base']} in {video['folder'] or '(root)'}.",
        f"Name tokens: SxxEyy {facts['codes'] or 'none'},",
        f"Season/Episode words {facts['words'] or 'none'},",
        f"brackets {facts['brackets'] or 'none'},",
        f"trailing title {facts['trailing_title']!r}.",
        f"Duration {int(duration)}s ({duration_label(duration)}).",
        f"{probe.get('width')}x{probe.get('height')} {probe.get('video_codec') or ''}.",
        f"Audio {probe.get('audio') or ['none']}. Subtitles {probe.get('subs') or ['none']}.",
    ]
    if opening:
        parts.append("Subtitle opening:\n" + opening[:1200])
    if ending:
        parts.append("Subtitle ending:\n" + ending[:800])
    return " ".join(parts[:8]) + (("\n" + "\n".join(parts[8:])) if len(parts) > 8 else "")


def download_file_facts(videos: list[dict]) -> list[dict]:
    rows = []
    for video in videos:
        probe = video.get("probe") or {}
        rows.append({
            "name": video.get("base") or video.get("name"),
            "duration_seconds": int(probe.get("duration") or 0),
            "duration": duration_label(probe.get("duration") or 0),
            "size": video.get("size") or 0,
            "audio": probe.get("audio") or [],
            "subtitles": probe.get("subs") or [],
            "subtitle_opening": (probe.get("subtitle_text") or "")[:1500],
            "subtitle_ending": (probe.get("subtitle_ending") or "")[:1000],
        })
    return rows


def episode_criteria(rows: list[dict], multi: bool = False) -> dict:
    criteria = {"skip": "Not an episode of this series."}
    if multi:
        criteria["multi"] = (
            "This one file actually contains two episodes. "
            "A season name or a missing episode number is not enough."
        )
    for row in rows:
        criteria[row["code"]] = row["title"] or row["code"]
    return criteria


def season_criteria(rows: list[dict]) -> dict:
    criteria = {
        "skip": "Not an episode of this series.",
        "multi": (
            "This one file actually contains two episodes. "
            "A season name or a missing episode number is not enough."
        ),
    }
    for n in sorted({row["season"] for row in rows}):
        criteria[f"s{n}"] = f"Season {n}"
    return criteria


def collisions(assigned: list[tuple[dict, list[str]]]) -> list[str]:
    seen = {}
    bad = []
    for video, codes in assigned:
        for code in codes:
            if code in seen and seen[code] != video["name"]:
                bad.append(code)
            seen[code] = video["name"]
    return list(dict.fromkeys(bad))


def map_lines(assigned: list[tuple[dict, list[str]]], rows: list[dict]) -> tuple[list, list]:
    by_code = {row["code"]: row for row in rows}
    lines = []
    skipped = []
    for video, codes in assigned:
        if not codes:
            skipped.append(video["base"])
            continue
        bits = []
        for code in codes:
            row = by_code.get(code)
            title = row["title"] if row else ""
            bits.append(f"{code} {title}".rstrip())
        lines.append((video, " / ".join(bits)))
    return lines, skipped


def decision_text(lines, skipped=()) -> str:
    body = [f"{text}  <-  {video['base']}" for video, text in lines]
    if skipped:
        body.append("skipped: " + ", ".join(skipped))
    return "\n".join(body)


def import_map_text(lines, skipped=()) -> str:
    """Human-readable file-to-episode map for import logs."""
    body = [f"{video['base']} -> {text}" for video, text in lines]
    if skipped:
        body.append("skipped: " + ", ".join(skipped))
    return "\n".join(body)


def movie_import_map(filename: str, title: str, year=None) -> str:
    """Human-readable file-to-movie map for import logs."""
    target = f"{title} ({year})" if year else title
    return f"{filename} -> {target}"


def map_text(assigned: list[tuple[dict, list[str]]]) -> str:
    lines = []
    for video, codes in assigned:
        if codes:
            lines.append(f"{video['name']} | {' '.join(codes)}")
    return "\n".join(lines) + "\n"


def english_tagged(video: dict) -> bool:
    probe = video.get("probe") or {}
    if any((lang or "").lower() in ENG for lang in probe.get("audio") or []):
        return True
    if any((lang or "").lower() in ENG for lang in probe.get("subs") or []):
        return True
    for rel in video.get("sidecars") or []:
        if re.search(r"\.(en|eng)\b", os.path.basename(rel), re.I):
            return True
    return False


def language_list(videos: list[dict], read_as_english: bool) -> str:
    names = []
    for video in videos:
        for lang in (video.get("probe") or {}).get("audio") or []:
            name = LANG_NAMES.get((lang or "").lower())
            if name and name not in names:
                names.append(name)
        if any((lang or "").lower() in ENG for lang in (video.get("probe") or {}).get("subs") or []):
            if "English" not in names:
                names.append("English")
        for rel in video.get("sidecars") or []:
            if re.search(r"\.(en|eng)\b", os.path.basename(rel), re.I) and "English" not in names:
                names.append("English")
    if read_as_english and "English" not in names:
        names.append("English")
    return ",".join(names)


def unique_quality(names: list[str]) -> str | None:
    counts = Counter(names)
    if len(counts) == 1:
        return names[0]
    return None


def lookup_quality(defs: list[dict], name: str) -> tuple[int, str]:
    names = []
    for item in defs:
        quality = item.get("quality") or item
        qname = quality.get("name")
        if qname:
            names.append(qname)
        if qname and qname.lower() == name.lower():
            return quality["id"], qname
    raise ValueError(f"unknown quality {name!r}. Arr has: {', '.join(names)}")


def lookup_languages(known_rows: list[dict], names: list[str]) -> list[dict]:
    known = {row["name"].lower(): row for row in known_rows if row.get("name")}
    out = []
    for name in names:
        hit = known.get(name.lower())
        if not hit:
            # Fall back to English rather than failing an otherwise good import.
            hit = known.get("english")
        if hit:
            out.append({"id": hit["id"], "name": hit["name"]})
    if not out and known.get("english"):
        english = known["english"]
        out.append({"id": english["id"], "name": english["name"]})
    return out
