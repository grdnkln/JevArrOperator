"""Import, reject, and leave helpers shared by Sonarr and Radarr assessment."""

from __future__ import annotations

import time

from app.arr.client import ArrError
from app.jobs.context import JobContext
from app.media.hardlink import ensure_hardlinks
from app.media.heuristics import lookup_languages, lookup_quality
from app.workflows.queue import leftover_waiting, queue_status_messages


def start_action(ctx: JobContext, group: dict, media_title: str) -> tuple[int, object]:
    action_id = ctx.store.create_action(
        ctx.job_id,
        "assess",
        arr=group["arr"],
        media_title=media_title,
        download_title=group.get("title") or "",
        download_id=group.get("download_id") or "",
    )
    log = ctx.log.bind(action_id)
    ctx.bus.publish({"type": "action", "action": ctx.store.action(action_id)})
    log.info(
        f"Assessing {group['arr']} download {group.get('title') or group.get('download_id')}",
        {
            "output_path": group.get("output_path"),
            "queue_ids": [item.get("id") for item in group.get("items") or []],
            "state": [item.get("trackedDownloadState") for item in group.get("items") or []],
        },
    )
    return action_id, log


def finish_action(
    ctx: JobContext, action_id: int, log, kind: str, reason: str, mapping: str | None = None
) -> None:
    ctx.store.finish_action(action_id, kind, kind, reason)
    ctx.counts["seen"] = ctx.counts.get("seen", 0) + 1
    ctx.counts[kind] = ctx.counts.get(kind, 0) + 1
    message = f"Decision: {kind}. {reason}"
    if mapping:
        message += "\n" + mapping
    log.info(message, {"map": mapping} if mapping else None)
    ctx.bus.publish({"type": "action", "action": ctx.store.action(action_id)})
    ctx.bus.publish({"type": "status"})


def leave(ctx: JobContext, action_id: int, log, reason: str) -> str:
    finish_action(ctx, action_id, log, "leave", reason)
    return "leave"


def reject_download(ctx: JobContext, group: dict, action_id: int, log, reason: str) -> str:
    if ctx.dry_run:
        finish_action(ctx, action_id, log, "reject", f"dry run: {reason}")
        return "reject"
    client = ctx.sonarr if group["arr"] == "sonarr" else ctx.radarr
    items = group.get("items") or []
    try:
        for item in items:
            queue_id = item.get("id")
            if queue_id is None:
                continue
            log.info(f"Removing queue item {queue_id} and blocklisting")
            client.remove_queue(int(queue_id), blocklist=True, remove_from_client=True)
        _search_again(client, group, log)
    except ArrError as exc:
        finish_action(ctx, action_id, log, "error", f"blocklist failed: {exc}")
        return "error"
    finish_action(ctx, action_id, log, "reject", reason)
    return "reject"


def clear_leftover_download(ctx: JobContext, group: dict, log, series_id: int | None = None) -> bool:
    """If Sonarr or Radarr still holds this download after import, remove it.

    Sonarr keeps a season-named pack in the queue when the files only cover
    part of that season. Once every mapped file is imported, the leftover
    rows are removed with blocklist and the missing episodes are searched.
    """
    client = ctx.sonarr if group["arr"] == "sonarr" else ctx.radarr
    time.sleep(2)
    leftover = leftover_waiting(client.queue(), group)
    if not leftover:
        return False
    messages = queue_status_messages(leftover)
    log.info(
        "Download still waiting after import",
        {
            "queue_ids": [item.get("id") for item in leftover],
            "states": [item.get("trackedDownloadState") for item in leftover],
            "messages": messages,
        },
    )
    if ctx.dry_run:
        log.info("Dry run: would remove leftover queue items with blocklist and search again")
        return True
    for item in leftover:
        queue_id = item.get("id")
        if queue_id is None:
            continue
        log.info(f"Removing leftover queue item {queue_id} and blocklisting")
        client.remove_queue(int(queue_id), blocklist=True, remove_from_client=True)
    _search_missing(client, group, log, series_id=series_id, leftover=leftover)
    return True


def _search_missing(client, group: dict, log, series_id: int | None, leftover: list[dict]) -> None:
    if group["arr"] == "radarr":
        movie_ids = sorted({
            item.get("movieId") for item in leftover if item.get("movieId")
        })
        if movie_ids:
            log.info("Searching Radarr again", {"movieIds": movie_ids})
            client.search_movies(movie_ids)
        return
    queued_ids = [item.get("episodeId") for item in leftover if item.get("episodeId")]
    missing = []
    if series_id:
        episodes = {ep.get("id"): ep for ep in client.episodes(int(series_id))}
        missing = [
            episode_id for episode_id in queued_ids
            if not (episodes.get(episode_id) or {}).get("hasFile")
        ]
    else:
        missing = queued_ids
    missing = sorted({episode_id for episode_id in missing if episode_id})
    if missing:
        log.info("Searching Sonarr episodes still missing", {"episodeIds": missing})
        client.search_episodes(missing)
        return
    _search_again(client, {**group, "items": leftover}, log)


def _search_again(client, group: dict, log) -> None:
    items = group.get("items") or []
    if group["arr"] == "radarr":
        movie_ids = sorted({item.get("movieId") for item in items if item.get("movieId")})
        if movie_ids:
            log.info("Searching Radarr again", {"movieIds": movie_ids})
            client.search_movies(movie_ids)
        return
    episode_ids = sorted({item.get("episodeId") for item in items if item.get("episodeId")})
    series_ids = sorted({item.get("seriesId") for item in items if item.get("seriesId")})
    seasons = sorted({
        (item.get("seriesId"), item.get("seasonNumber"))
        for item in items
        if item.get("seriesId") and item.get("seasonNumber") is not None and not item.get("episodeId")
    })
    if episode_ids:
        log.info("Searching Sonarr episodes again", {"episodeIds": episode_ids})
        client.search_episodes(episode_ids)
        return
    if seasons:
        for series_id, season_number in seasons:
            log.info("Searching Sonarr season again", {"seriesId": series_id, "season": season_number})
            client.search_season(series_id, season_number)
        return
    for series_id in series_ids:
        log.info("Searching Sonarr series again", {"seriesId": series_id})
        client.search_series(series_id)


def import_sonarr(ctx: JobContext, group: dict, series: dict, decision: dict, log) -> None:
    sonarr = ctx.sonarr
    quality = lookup_quality(sonarr.quality_definitions(), decision["quality"])
    languages = lookup_languages(
        sonarr.languages(),
        [part.strip() for part in (decision.get("languages") or "").split(",") if part.strip()],
    )
    files = []
    folder = (group.get("output_path") or "").rstrip("/").split("/")[-1]
    download_id = group.get("download_id") or ""
    for video, codes in decision["assigned"]:
        if not codes:
            continue
        ids = []
        for code in codes:
            row = decision["rows_by_code"][code]
            ids.append(row["id"])
        kind = "multiEpisode" if len(ids) > 1 else "singleEpisode"
        files.append({
            "path": video["path"],
            "folderName": folder,
            "seriesId": series["id"],
            "episodeIds": ids,
            "quality": {
                "quality": {"id": quality[0], "name": quality[1]},
                "revision": {"version": 1, "real": 0, "isRepack": False},
            },
            "languages": languages,
            "releaseGroup": decision.get("group") or "",
            "downloadId": download_id,
            "indexerFlags": 0,
            "releaseType": kind,
        })
    if not files:
        raise ArrError("no files to import")
    log.info("Sending Sonarr ManualImport", {"files": [
        {"path": item["path"], "episodeIds": item["episodeIds"]} for item in files
    ]})
    command = sonarr.manual_import_command(files, import_mode="copy")
    command_id = command.get("id")
    result = sonarr.wait_command(command_id)
    status = (result.get("status") or "").lower()
    log.info(f"Sonarr ManualImport {status}", {"command": result})
    if status != "completed":
        # Some Sonarr versions mark ManualImport failed after a successful hardlink.
        if not _sonarr_files_landed(sonarr, series["id"], decision):
            raise ArrError(result.get("exception") or result.get("message") or f"import {status}")
        log.warn("Sonarr reported a failed command, but the library files are present")
    _check_sonarr_hardlinks(sonarr, series["id"], decision, log)


def _sonarr_files_landed(sonarr, series_id: int, decision: dict) -> bool:
    episodes = {ep["id"]: ep for ep in sonarr.episodes(series_id)}
    files = {item["id"]: item for item in sonarr.episode_files(series_id)}
    for video, codes in decision["assigned"]:
        if not codes:
            continue
        for code in codes:
            episode = episodes.get(decision["rows_by_code"][code]["id"]) or {}
            episode_file = files.get(episode.get("episodeFileId"))
            if not episode_file:
                return False
    return True


def _check_sonarr_hardlinks(sonarr, series_id: int, decision: dict, log) -> None:
    episodes = {ep["id"]: ep for ep in sonarr.episodes(series_id)}
    files = {item["id"]: item for item in sonarr.episode_files(series_id)}
    pairs = []
    for video, codes in decision["assigned"]:
        if not codes:
            continue
        dests = set()
        for code in codes:
            episode = episodes.get(decision["rows_by_code"][code]["id"]) or {}
            episode_file = files.get(episode.get("episodeFileId"))
            if episode_file and episode_file.get("path"):
                dests.add(episode_file["path"])
        if len(dests) == 1:
            pairs.append({"src": video["path"], "dst": dests.pop(), "size": video.get("size") or 0})
    if not pairs:
        return
    results = ensure_hardlinks(pairs)
    log.info("Hardlink check", {"results": results})
    bad = [row for row in results if not row.get("ok")]
    if bad:
        log.warn("Hardlink check found issues", {"results": bad})


def import_radarr(ctx: JobContext, group: dict, movie: dict, video: dict, decision: dict, log) -> None:
    radarr = ctx.radarr
    quality = lookup_quality(radarr.quality_definitions(), decision["quality"])
    languages = lookup_languages(
        radarr.languages(),
        [part.strip() for part in (decision.get("languages") or "").split(",") if part.strip()],
    )
    folder = (group.get("output_path") or "").rstrip("/").split("/")[-1]
    files = [{
        "path": video["path"],
        "folderName": folder,
        "movieId": movie["id"],
        "quality": {
            "quality": {"id": quality[0], "name": quality[1]},
            "revision": {"version": 1, "real": 0, "isRepack": False},
        },
        "languages": languages,
        "releaseGroup": decision.get("group") or "",
        "downloadId": group.get("download_id") or "",
        "indexerFlags": 0,
    }]
    log.info("Sending Radarr ManualImport", {"path": video["path"], "movieId": movie["id"]})
    command = radarr.manual_import_command(files, import_mode="copy")
    result = radarr.wait_command(command.get("id"))
    status = (result.get("status") or "").lower()
    log.info(f"Radarr ManualImport {status}", {"command": result})
    fresh = radarr.movie(movie["id"])
    file_id = fresh.get("movieFileId") or (fresh.get("movieFile") or {}).get("id")
    if status != "completed" and not file_id:
        raise ArrError(result.get("exception") or result.get("message") or f"import {status}")
    if file_id:
        movie_file = fresh.get("movieFile") or radarr.movie_file(file_id)
        dest = (movie_file or {}).get("path")
        if dest:
            results = ensure_hardlinks([{
                "src": video["path"], "dst": dest, "size": video.get("size") or 0,
            }])
            log.info("Hardlink check", {"results": results})
