"""Jev-backed classification and episode mapping, ported from import-ready.py."""

from __future__ import annotations

from collections import Counter

from app.jev.client import Answers, JevClient
from app.media.heuristics import (
    MAP_NOTE,
    WIDE_SERIES,
    catalogue_line,
    decision_text,
    english_tagged,
    episode_criteria,
    duration_label,
    file_blurb,
    group_tokens,
    language_list,
    map_lines,
    quality_name,
    season_criteria,
    sibling_subs,
    unique_quality,
)


def classify(jev: JevClient, state: dict, videos: list[dict]) -> tuple[list[dict], list[str]]:
    from typesafe_sdk import Choice

    folders: dict[str, list[dict]] = {}
    order = []
    for video in videos:
        if video["folder"] not in folders:
            order.append(video["folder"])
            folders[video["folder"]] = []
        folders[video["folder"]].append(video)
    questions = {}
    for i, folder in enumerate(order):
        listing = "\n".join(
            f"{video['base']}  {int(video['probe'].get('duration') or 0)}s "
            f"({duration_label(video['probe'].get('duration') or 0)})  "
            f"{video['probe'].get('width')}x{video['probe'].get('height')}"
            for video in folders[folder]
        )
        questions[f"d{i}"] = Choice(
            instructions=(
                f"What is in this folder of {state['series']}? "
                f"{folder or '(root)'}\n{listing}"
            ),
            criteria={
                "episodes": "Every video here is an episode of this series.",
                "extras": "Menus, openings, endings, credits, or other extras. Not episodes.",
                "other": "A different series. Do not import it into this series.",
                "mixed": "This folder mixes episodes, extras, or another series.",
            },
        )
    answers = Answers()
    jev.collect(state, questions, answers)
    chosen = []
    notes = []
    for i, folder in enumerate(order):
        label = answers.choices[f"d{i}"].choice
        group = folders[folder]
        if label == "episodes":
            chosen.extend(group)
        elif label == "other":
            notes.append(folder or "(root)")
        elif label == "mixed":
            files, others = classify_files(jev, state, group)
            chosen.extend(files)
            notes.extend(others)
    return chosen, notes


def classify_files(jev: JevClient, state: dict, videos: list[dict]) -> tuple[list[dict], list[str]]:
    from typesafe_sdk import Choice

    questions = {}
    for i, video in enumerate(videos):
        questions[f"m{i}"] = Choice(
            instructions=f"What is this file from {state['series']}? " + file_blurb(video),
            criteria={
                "episode": "An episode of this series.",
                "extra": "A menu, opening, ending, credits, or other extra.",
                "other": "A different series.",
            },
        )
    answers = Answers()
    jev.collect(state, questions, answers)
    chosen, notes = [], []
    for i, video in enumerate(videos):
        label = answers.choices[f"m{i}"].choice
        if label == "episode":
            chosen.append(video)
        elif label == "other":
            notes.append(video["base"])
    return chosen, notes


def _codes_from(choice, jev: JevClient, state: dict, video: dict, rows: list[dict]) -> list[str]:
    if choice in ("skip", "", None):
        return []
    if choice == "multi":
        return two_codes(jev, state, video, rows)
    if choice in {row["code"] for row in rows}:
        return [choice]
    return []


def two_codes(jev: JevClient, state: dict, video: dict, rows: list[dict]) -> list[str]:
    from typesafe_sdk import Choice

    if len(rows) <= WIDE_SERIES:
        criteria = episode_criteria(rows, multi=False)
        first = jev.ask(state, {"a": Choice(
            instructions=(
                "Which is the first episode in this file? Use duration and subtitle text. "
                "If this file is a single episode, that episode is the first. "
                + file_blurb(video)
            ),
            criteria=criteria,
        )}).choices["a"].choice
        second = jev.ask(state, {"b": Choice(
            instructions=(
                "Which is the second episode in this file? Use duration and subtitle text. "
                "If this file contains only one episode, answer skip. "
                + file_blurb(video)
            ),
            criteria=criteria,
        )}).choices["b"].choice
        return [code for code in (first, second) if code and code != "skip"]
    codes = []
    for which in ("first", "second"):
        season = jev.ask(state, {"s": Choice(
            instructions=(
                f"Which season is the {which} episode in this file? "
                "If this file contains only one episode, answer skip for the second. "
                + file_blurb(video)
            ),
            criteria=season_criteria(rows),
        )}).choices["s"].choice
        if not season.startswith("s") or season in {"skip", "multi"}:
            continue
        eps = [row for row in rows if row["season"] == int(season[1:])]
        code = jev.ask(state, {"e": Choice(
            instructions=f"Which episode is the {which} one in this file? " + file_blurb(video),
            criteria=episode_criteria(eps, multi=False),
        )}).choices["e"].choice
        if code and code != "skip":
            codes.append(code)
    return list(dict.fromkeys(codes))


def assign(jev: JevClient, state: dict, videos: list[dict], rows: list[dict]):
    if not videos:
        return []
    if len(rows) <= WIDE_SERIES:
        return assign_wide(jev, state, videos, rows)
    return assign_narrow(jev, state, videos, rows)


def assign_wide(jev: JevClient, state: dict, videos: list[dict], rows: list[dict]):
    from typesafe_sdk import Choice

    criteria = episode_criteria(rows, multi=True)
    by_name = {}
    for start in range(0, len(videos), 4):
        chunk = videos[start:start + 4]
        questions = {}
        for offset, video in enumerate(chunk):
            questions[f"f{start + offset}"] = Choice(
                instructions=(
                    "Which Sonarr episode is this file? "
                    + file_blurb(video) + " " + MAP_NOTE
                ),
                criteria=criteria,
            )
        answers = Answers()
        jev.collect(state, questions, answers)
        for offset, video in enumerate(chunk):
            choice = answers.choices[f"f{start + offset}"].choice
            by_name[video["name"]] = _codes_from(choice, jev, state, video, rows)
    return [(video, by_name.get(video["name"], [])) for video in videos]


def assign_narrow(jev: JevClient, state: dict, videos: list[dict], rows: list[dict]):
    from typesafe_sdk import Choice

    questions = {}
    for i, video in enumerate(videos):
        questions[f"s{i}"] = Choice(
            instructions="Which season is this file? " + file_blurb(video) + " " + MAP_NOTE,
            criteria=season_criteria(rows),
        )
    seasons = Answers()
    jev.collect(state, questions, seasons)
    by_name = {}
    pending = []
    for i, video in enumerate(videos):
        choice = seasons.choices[f"s{i}"].choice
        if choice == "skip":
            by_name[video["name"]] = []
        elif choice == "multi":
            pending.append((video, None))
        elif choice.startswith("s") and choice[1:].isdigit():
            pending.append((video, int(choice[1:])))
        else:
            by_name[video["name"]] = []
    by_season: dict[int, list] = {}
    for video, season in pending:
        if season is None:
            by_name[video["name"]] = two_codes(jev, state, video, rows)
            continue
        by_season.setdefault(season, []).append(video)
    for season, group in by_season.items():
        eps = [row for row in rows if row["season"] == season]
        criteria = episode_criteria(eps, multi=True)
        for start in range(0, len(group), 6):
            chunk = group[start:start + 6]
            questions = {}
            for offset, video in enumerate(chunk):
                questions[f"e{start + offset}"] = Choice(
                    instructions=(
                        f"Which season {season} episode is this file? "
                        + file_blurb(video) + " " + MAP_NOTE
                    ),
                    criteria=criteria,
                )
            answers = Answers()
            jev.collect(state, questions, answers)
            for offset, video in enumerate(chunk):
                choice = answers.choices[f"e{start + offset}"].choice
                if choice == "multi":
                    by_name[video["name"]] = two_codes(jev, state, video, rows)
                elif choice in {row["code"] for row in eps}:
                    by_name[video["name"]] = [choice]
                else:
                    by_name[video["name"]] = []
    return [(video, by_name.get(video["name"], [])) for video in videos]


def confirm(jev: JevClient, state: dict, lines, skipped) -> bool:
    from typesafe_sdk import Noul

    body_lines = []
    for video, text in lines:
        probe = video.get("probe") or {}
        duration = probe.get("duration") or 0
        body_lines.append(
            f"{text}  <-  {video['base']}  {int(duration)}s ({duration_label(duration)})"
        )
        opening = (probe.get("subtitle_text") or "").strip()
        ending = (probe.get("subtitle_ending") or "").strip()
        if opening:
            body_lines.append("subtitle opening: " + opening[:600].replace("\n", " / "))
        if ending:
            body_lines.append("subtitle ending: " + ending[:400].replace("\n", " / "))
    body = "\n".join(body_lines)
    left_out = "\n".join(skipped) or "(none)"
    result = jev.ask({**state, "map": body, "skipped_files": left_out}, {
        "ok": Noul(
            instructions=(
                "Is every line of this map the right episode, and is every skipped "
                "file not an episode of this series? Use the file duration, the "
                "episode runtime, and the subtitle text. A season name is not proof "
                "that one file holds two episodes or the whole season. A season or "
                "the series that this map covers completely will replace the copies "
                "already on disk, including a higher resolution. A partial season "
                "replaces only the mapped episodes."
            ),
            criteria={
                "true": "Every mapped file is that episode, and every skipped file should stay out.",
                "false": "A line is the wrong episode, or an episode file was skipped.",
            },
        ),
    })
    return result.nouls["ok"].noul >= 0.5


def subtitle_english(jev: JevClient, state: dict, videos: list[dict], names: list[str], probe_fn) -> tuple[bool, bool]:
    from typesafe_sdk import Noul

    for video in videos:
        video["sidecars"] = sibling_subs(video["name"], names)
    if any(english_tagged(video) for video in videos):
        return True, False
    paths = []
    owners = []
    path_by_name = {video["name"]: video.get("path") for video in videos}
    for video in videos:
        for rel in video["sidecars"]:
            sidecar_path = video.get("sidecar_paths", {}).get(rel)
            if not sidecar_path:
                folder = video.get("folder_path") or ""
                sidecar_path = f"{folder.rstrip('/')}/{rel.split('/')[-1]}" if folder else rel
            paths.append(sidecar_path)
            owners.append(video)
    if paths:
        for video, row in zip(owners, probe_fn(paths)):
            text = (row.get("subtitle_text") or "").strip()
            if text:
                video["extra_text"] = (video.get("extra_text") or "") + "\n" + text
    chunks = []
    for video in videos:
        text = (
            (video["probe"].get("subtitle_text") or "") + "\n" + (video.get("extra_text") or "")
        ).strip()
        if text:
            chunks.append(f"{video['base']}\n{text[:1500]}")
    if not chunks:
        return False, False
    sample = "\n\n".join(chunks)[:6000]
    result = jev.ask({**state, "subtitle_text": sample}, {
        "english": Noul(
            instructions="Is this subtitle text English? The audio and subtitle tags did not say English.",
            criteria={
                "true": "The words are English.",
                "false": "The words are not English.",
            },
        ),
    })
    return result.nouls["english"].noul >= 0.5, True


def choose_quality(jev: JevClient, state: dict, videos: list[dict], release_name: str) -> str:
    from typesafe_sdk import Choice

    names = [
        quality_name(video["probe"].get("height") or 0, f"{release_name} {video['base']}")
        for video in videos
    ]
    only = unique_quality(names)
    if only:
        return only
    counts = Counter(names)
    criteria = {name: f"{count} mapped files" for name, count in counts.most_common()}
    answer = jev.ask({**state, "qualities": dict(counts)}, {
        "quality": Choice(
            instructions="These mapped files do not share one quality. Which quality should the import use?",
            criteria=criteria,
        ),
    }).choices["quality"]
    return answer.choice if answer.choice in criteria else counts.most_common(1)[0][0]


def choose_group(jev: JevClient, state: dict, tokens: list[str]) -> str:
    from typesafe_sdk import Choice

    if not tokens:
        return ""
    criteria = {token: "A group token from the release name." for token in tokens}
    criteria["none"] = "This release has no group."
    answer = jev.ask({**state, "group_tokens": tokens}, {
        "group": Choice(
            instructions=(
                "Which token is the release group? A resolution, codec, audio, or source "
                "word is not the group. none means there is no group."
            ),
            criteria=criteria,
        ),
    }).choices["group"]
    if answer.choice == "none" or answer.choice not in criteria:
        return ""
    return answer.choice


def assess_movie(jev: JevClient, state: dict, video: dict) -> str:
    from typesafe_sdk import Choice

    result = jev.ask(state, {
        "movie": Choice(
            instructions=(
                f"Is this file the requested movie {state.get('movie')}? "
                + file_blurb(video)
            ),
            criteria={
                "match": "This is the requested movie.",
                "sample": "This is a sample, trailer, or extra, not the feature.",
                "wrong": "This is a different title, a CAM/TS, or otherwise the wrong content.",
            },
        ),
    })
    return result.choices["movie"].choice


# Keep catalogue_line imported for callers that build state.
__all__ = [
    "assess_movie",
    "assign",
    "catalogue_line",
    "choose_group",
    "choose_quality",
    "classify",
    "confirm",
    "decision_text",
    "group_tokens",
    "language_list",
    "map_lines",
    "subtitle_english",
]
