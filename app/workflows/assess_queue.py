"""Assess Sonarr and Radarr downloads that are waiting to import."""

from __future__ import annotations

from app.arr.client import ArrError
from app.jev.mapping import (
    assess_movie,
    assign,
    catalogue_line,
    choose_group,
    choose_quality,
    classify,
    confirm,
    language_list,
    map_lines,
    subtitle_english,
)
from app.jev.rules import RULES
from app.jobs.context import JobContext
from app.media.heuristics import (
    catalogue,
    collisions,
    decision_text,
    download_file_facts,
    group_tokens,
    import_map_text,
    library_tracks,
    map_text,
    movie_import_map,
    sibling_subs,
)
from app.media.probe import probe_inventory
from app.workflows.actions import (
    clear_leftover_download,
    finish_action,
    import_radarr,
    import_sonarr,
    leave,
    reject_download,
    start_action,
    _sonarr_files_landed,
)
from app.workflows.prepare import inventory_for_group, prepare_videos
from app.workflows.queue import group_waiting


def _attach_sidecar_samples(videos: list[dict], names: list[str]) -> None:
    """Fill subtitle samples from a sidecar when the video has no embedded text."""
    for video in videos:
        probe = video.setdefault("probe", {})
        if (probe.get("subtitle_text") or "").strip():
            continue
        folder = video.get("folder_path") or ""
        for rel in sibling_subs(video["name"], names):
            sidecar = f"{folder.rstrip('/')}/{rel.split('/')[-1]}" if folder else rel
            rows = probe_inventory([sidecar])
            if not rows:
                continue
            text = (rows[0].get("subtitle_text") or "").strip()
            ending = (rows[0].get("subtitle_ending") or "").strip()
            if text:
                probe["subtitle_text"] = text
                probe["subtitle_ending"] = ending
                break


def run(ctx: JobContext) -> dict:
    groups = []
    errors = []
    if ctx.sonarr.configured:
        try:
            records = ctx.sonarr.queue()
            waiting = group_waiting(records, "sonarr")
            ctx.log.info(f"Sonarr queue: {len(records)} items, {len(waiting)} waiting to import")
            groups.extend(waiting)
        except ArrError as exc:
            errors.append(f"Sonarr queue failed: {exc}")
            ctx.log.error(str(exc))
    else:
        ctx.log.warn("Sonarr is not configured")
    if ctx.radarr.configured:
        try:
            records = ctx.radarr.queue()
            waiting = group_waiting(records, "radarr")
            ctx.log.info(f"Radarr queue: {len(records)} items, {len(waiting)} waiting to import")
            groups.extend(waiting)
        except ArrError as exc:
            errors.append(f"Radarr queue failed: {exc}")
            ctx.log.error(str(exc))
    else:
        ctx.log.warn("Radarr is not configured")

    if not groups:
        ctx.log.info("No downloads are waiting to import")
        return {"counts": ctx.counts, "errors": errors}

    for group in groups:
        ctx.check_cancel()
        if group["arr"] == "sonarr":
            assess_sonarr(ctx, group)
        else:
            assess_radarr(ctx, group)
    return {"counts": ctx.counts, "errors": errors}


def _candidates(client, group: dict, series_id=None, movie_id=None) -> list[dict]:
    download_id = group.get("download_id") or None
    folder = group.get("output_path") or None
    items = []
    try:
        if download_id:
            kwargs = {"download_id": download_id, "filter_existing": False}
            if series_id:
                kwargs["series_id"] = series_id
            if movie_id:
                kwargs["movie_id"] = movie_id
            items = client.manual_import(**kwargs)
    except ArrError:
        items = []
    if items:
        return items
    if folder:
        try:
            kwargs = {"folder": folder, "filter_existing": False}
            if series_id:
                kwargs["series_id"] = series_id
            if movie_id:
                kwargs["movie_id"] = movie_id
            return client.manual_import(**kwargs)
        except ArrError:
            return []
    return []


def assess_sonarr(ctx: JobContext, group: dict) -> None:
    items = group.get("items") or []
    series_id = next((item.get("seriesId") for item in items if item.get("seriesId")), None)
    media_title = ""
    series = None
    if series_id:
        try:
            series = ctx.sonarr.series(int(series_id))
            media_title = series.get("title") or ""
        except ArrError as exc:
            media_title = (items[0].get("series") or {}).get("title") or group.get("title") or ""
            action_id, log = start_action(ctx, group, media_title)
            leave(ctx, action_id, log, f"could not load series: {exc}")
            return
    else:
        media_title = group.get("title") or "unknown series"
    action_id, log = start_action(ctx, group, media_title or group.get("title") or "")
    jev = ctx.jev.bind(log)
    try:
        if not series_id or series is None:
            reject_download(ctx, group, action_id, log, "queue item has no series")
            return
        candidates = _candidates(ctx.sonarr, group, series_id=int(series_id))
        log.info(f"Manual import candidates: {len(candidates)}")
        files = inventory_for_group(group.get("output_path") or "", candidates, ctx.settings.data_root)
        if not files:
            leave(ctx, action_id, log, "download files are not visible in this container")
            return
        videos, others, problem, disposition = prepare_videos(files)
        if videos:
            _attach_sidecar_samples(videos, [item["name"] for item in files])
        log.info("Probe complete", {
            "files": len(files),
            "videos": 0 if not videos else len(videos),
            "problem": problem,
            "download_files": download_file_facts(videos or []),
        })
        if disposition == "leave":
            leave(ctx, action_id, log, problem)
            return
        if disposition == "reject":
            reject_download(ctx, group, action_id, log, problem)
            return
        episodes = ctx.sonarr.episodes(int(series_id))
        files_by_id = {item["id"]: item for item in ctx.sonarr.episode_files(int(series_id))}
        rows = catalogue(episodes, files_by_id)
        episodes_by_id = {episode.get("id"): episode for episode in episodes}
        hints = []
        for item in candidates:
            mapped = [ep.get("id") for ep in (item.get("episodes") or []) if ep.get("id")]
            hints.append({
                "path": item.get("path"),
                "name": item.get("relativePath") or item.get("name"),
                "sonarr_episodes": mapped,
                "rejections": item.get("rejections") or [],
            })
        state = {
            "series": series.get("title"),
            "year": series.get("year"),
            "download": group.get("title"),
            "download_video_count": len(videos),
            "download_files": download_file_facts(videos),
            "other_files": others,
            "queue_episodes": [
                {
                    "episodeId": item.get("episodeId"),
                    "season": item.get("seasonNumber"),
                    "episode": (episodes_by_id.get(item.get("episodeId")) or {}).get("episodeNumber"),
                    "title": (
                        ((item.get("episode") or {}).get("title"))
                        or (episodes_by_id.get(item.get("episodeId")) or {}).get("title")
                    ),
                    "runtime": (episodes_by_id.get(item.get("episodeId")) or {}).get("runtime"),
                }
                for item in items
            ],
            "episodes": [catalogue_line(row) for row in rows],
            "library_tracks": library_tracks(episodes, files_by_id),
            "sonarr_hints": hints,
            "rules": RULES,
        }
        try:
            decision, detail, outcome = decide_sonarr(
                jev, state, videos, others, rows, [item["name"] for item in files], group.get("title") or ""
            )
        except Exception as exc:
            from typesafe_sdk import TypeSafeAPIError
            if isinstance(exc, TypeSafeAPIError) or "JEV_API_KEY" in str(exc):
                leave(ctx, action_id, log, f"Jev failed: {exc}")
                return
            raise
        if outcome == "reject":
            reject_download(ctx, group, action_id, log, detail)
            return
        if outcome == "leave":
            leave(ctx, action_id, log, detail)
            return
        mapping = import_map_text(decision["lines"], decision.get("skipped_names") or [])
        log.info("Import map\n" + mapping, {"map": mapping})
        if ctx.dry_run:
            finish_action(
                ctx, action_id, log, "import", f"dry run: {decision['summary']}", mapping
            )
            return
        try:
            import_sonarr(ctx, group, series, decision, log)
        except Exception as exc:
            if not _sonarr_files_landed(ctx.sonarr, int(series_id), decision):
                finish_action(ctx, action_id, log, "error", f"import failed: {exc}")
                return
            log.warn(f"Import reported a failure, but the mapped files are present: {exc}")
        try:
            clear_leftover_download(ctx, group, log, series_id=int(series_id))
        except Exception as exc:
            finish_action(ctx, action_id, log, "error", f"imported, but leftover queue cleanup failed: {exc}")
            return
        finish_action(ctx, action_id, log, "import", decision["summary"], mapping)
    except Exception as exc:
        finish_action(ctx, action_id, log, "error", str(exc))


def decide_sonarr(jev, state, videos, others, rows, names, release_name):
    chosen, notes = classify(jev, state, videos)
    for note in notes:
        state.setdefault("other_series", []).append(note)
    if not chosen:
        return None, "no episodes of this series", "reject"
    assigned = assign(jev, state, chosen, rows)
    if collisions(assigned):
        state["rejected_map"] = "two files were given the same episode"
        assigned = assign(jev, state, chosen, rows)
        bad = collisions(assigned)
        if bad:
            names_hit = [video["base"] for video, codes in assigned if bad[0] in codes]
            return None, f"two files for {bad[0]}: " + " and ".join(names_hit), "leave"
    lines, skipped = map_lines(assigned, rows)
    if not lines:
        return None, "no episodes of this series", "reject"
    if not confirm(jev, state, lines, skipped):
        state["rejected_map"] = decision_text(lines, skipped)
        assigned = assign(jev, state, chosen, rows)
        bad = collisions(assigned)
        if bad:
            names_hit = [video["base"] for video, codes in assigned if bad[0] in codes]
            return None, (
                f"Jev rejected the episode map, then two files for {bad[0]}: "
                + " and ".join(names_hit)
            ), "leave"
        lines, skipped = map_lines(assigned, rows)
        if not lines or not confirm(jev, state, lines, skipped):
            shown = decision_text(lines, skipped) if lines else state.get("rejected_map")
            return None, "Jev rejected the episode map\n" + (shown or ""), "leave"
    mapped = [video for video, codes in assigned if codes]
    path_index = {}
    for video in videos:
        path_index[video["name"]] = video["path"]
        folder = video.get("folder") or ""
        for other in names:
            if other.replace("\\", "/").startswith((folder + "/") if folder else ""):
                path_index[other] = video.get("folder_path", "") + "/" + other.split("/")[-1]
    for video in mapped:
        video["sidecar_paths"] = {}
    ok, read_as_english = subtitle_english(jev, state, mapped, names, probe_inventory)
    if not ok:
        return None, "no English audio or subtitles", "reject"
    languages = language_list(mapped, read_as_english)
    if not languages:
        return None, "no English audio or subtitles", "reject"
    quality = choose_quality(jev, state, mapped, release_name)
    tokens = group_tokens(release_name, *(video["base"] for video in mapped))
    group = choose_group(jev, state, tokens)
    rows_by_code = {row["code"]: row for row in rows}
    summary = f"{len(lines)} mapped, {quality}" + (f", {group}" if group else "")
    decision = {
        "assigned": assigned,
        "lines": lines,
        "skipped_names": skipped,
        "quality": quality,
        "languages": languages,
        "group": group,
        "rows_by_code": rows_by_code,
        "text": map_text(assigned),
        "summary": summary,
        "code_ids": {},
    }
    return decision, "", "import"


def assess_radarr(ctx: JobContext, group: dict) -> None:
    items = group.get("items") or []
    movie_id = next((item.get("movieId") for item in items if item.get("movieId")), None)
    movie = None
    media_title = group.get("title") or ""
    if movie_id:
        try:
            movie = ctx.radarr.movie(int(movie_id))
            media_title = movie.get("title") or media_title
        except ArrError as exc:
            action_id, log = start_action(ctx, group, media_title)
            leave(ctx, action_id, log, f"could not load movie: {exc}")
            return
    action_id, log = start_action(ctx, group, media_title)
    jev = ctx.jev.bind(log)
    try:
        if not movie_id or movie is None:
            reject_download(ctx, group, action_id, log, "queue item has no movie")
            return
        candidates = _candidates(ctx.radarr, group, movie_id=int(movie_id))
        log.info(f"Manual import candidates: {len(candidates)}")
        files = inventory_for_group(group.get("output_path") or "", candidates, ctx.settings.data_root)
        if not files:
            leave(ctx, action_id, log, "download files are not visible in this container")
            return
        videos, others, problem, disposition = prepare_videos(files)
        if videos:
            _attach_sidecar_samples(videos, [item["name"] for item in files])
        log.info("Probe complete", {
            "files": len(files),
            "videos": 0 if not videos else len(videos),
            "problem": problem,
            "download_files": download_file_facts(videos or []),
        })
        if disposition == "leave":
            leave(ctx, action_id, log, problem)
            return
        if disposition == "reject":
            reject_download(ctx, group, action_id, log, problem)
            return
        feature = max(videos, key=lambda video: (video.get("size") or 0, video["probe"].get("duration") or 0))
        state = {
            "movie": movie.get("title"),
            "year": movie.get("year"),
            "download": group.get("title"),
            "overview": (movie.get("overview") or "")[:800],
            "download_video_count": len(videos),
            "download_files": download_file_facts(videos),
            "files": [
                {
                    "name": video["base"],
                    "duration": video["probe"].get("duration"),
                    "size": video.get("size"),
                    "height": video["probe"].get("height"),
                }
                for video in videos
            ],
            "rules": RULES,
        }
        try:
            if len(videos) > 1:
                # Ask about the largest file; extras beside a feature are ignored unless Jev rejects it.
                pass
            label = assess_movie(jev, state, feature)
        except Exception as exc:
            from typesafe_sdk import TypeSafeAPIError
            if isinstance(exc, TypeSafeAPIError) or "JEV_API_KEY" in str(exc):
                leave(ctx, action_id, log, f"Jev failed: {exc}")
                return
            raise
        if label == "sample":
            reject_download(ctx, group, action_id, log, f"sample {feature['base']}")
            return
        if label != "match":
            reject_download(ctx, group, action_id, log, f"wrong content {feature['base']}")
            return
        names = [item["name"] for item in files]
        try:
            ok, read_as_english = subtitle_english(jev, state, [feature], names, probe_inventory)
            if not ok:
                reject_download(ctx, group, action_id, log, "no English audio or subtitles")
                return
            languages = language_list([feature], read_as_english)
            if not languages:
                reject_download(ctx, group, action_id, log, "no English audio or subtitles")
                return
            quality = choose_quality(jev, state, [feature], group.get("title") or "")
            tokens = group_tokens(group.get("title") or "", feature["base"])
            release_group = choose_group(jev, state, tokens)
        except Exception as exc:
            from typesafe_sdk import TypeSafeAPIError
            if isinstance(exc, TypeSafeAPIError) or "JEV_API_KEY" in str(exc):
                leave(ctx, action_id, log, f"Jev failed: {exc}")
                return
            raise
        mapping = movie_import_map(
            feature["base"],
            movie.get("title") or media_title,
            movie.get("year"),
        )
        decision = {
            "quality": quality,
            "languages": languages,
            "group": release_group,
            "summary": f"{feature['base']} {quality}" + (f" {release_group}" if release_group else ""),
            "map": mapping,
        }
        log.info("Import map\n" + mapping, {"map": mapping, **decision})
        if ctx.dry_run:
            finish_action(
                ctx, action_id, log, "import", f"dry run: {decision['summary']}", mapping
            )
            return
        try:
            import_radarr(ctx, group, movie, feature, decision, log)
        except Exception as exc:
            finish_action(ctx, action_id, log, "error", f"import failed: {exc}")
            return
        try:
            clear_leftover_download(ctx, group, log)
        except Exception as exc:
            finish_action(ctx, action_id, log, "error", f"imported, but leftover queue cleanup failed: {exc}")
            return
        finish_action(ctx, action_id, log, "import", decision["summary"], mapping)
    except Exception as exc:
        finish_action(ctx, action_id, log, "error", str(exc))
