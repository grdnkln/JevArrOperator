import os
import tempfile
from pathlib import Path

from app.media.heuristics import collisions, import_map_text, movie_import_map, sample_names
from app.workflows.prepare import prepare_videos


def test_sample_name_is_detected():
    videos = [{
        "name": "Show.S01E01.sample.mkv",
        "base": "Show.S01E01.sample.mkv",
        "folder": "",
        "probe": {"duration": 40},
    }]
    assert sample_names(videos) == ["Show.S01E01.sample.mkv"]


def test_short_clip_beside_episode_is_sample():
    videos = [
        {
            "name": "Show.S01E01.1080p.mkv",
            "base": "Show.S01E01.1080p.mkv",
            "folder": "",
            "probe": {"duration": 1400},
        },
        {
            "name": "Show.S01E01.1080p.clip.mkv",
            "base": "Show.S01E01.1080p.clip.mkv",
            "folder": "",
            "probe": {"duration": 45},
        },
    ]
    hits = sample_names(videos)
    assert "Show.S01E01.1080p.clip.mkv" in hits
    assert "Show.S01E01.1080p.mkv" not in hits


def test_collisions_detect_two_files_for_one_episode():
    assigned = [
        ({"name": "a.mkv"}, ["S01E01"]),
        ({"name": "b.mkv"}, ["S01E01"]),
    ]
    assert collisions(assigned) == ["S01E01"]


def test_import_map_lists_file_to_episode():
    lines = [
        ({"base": "Show.S01E01.mkv"}, "S01E01 Pilot"),
        ({"base": "Show.S01E02E03.mkv"}, "S01E02 Two / S01E03 Three"),
    ]
    text = import_map_text(lines, skipped=["extra.mkv"])
    assert "Show.S01E01.mkv -> S01E01 Pilot" in text
    assert "Show.S01E02E03.mkv -> S01E02 Two / S01E03 Three" in text
    assert "skipped: extra.mkv" in text


def test_movie_import_map_names_file_and_movie():
    assert movie_import_map("Dune.2021.1080p.mkv", "Dune", 2021) == "Dune.2021.1080p.mkv -> Dune (2021)"
    assert movie_import_map("Film.mkv", "Film") == "Film.mkv -> Film"


def test_no_collision_when_files_map_uniquely():
    assigned = [
        ({"name": "a.mkv"}, ["S01E01"]),
        ({"name": "b.mkv"}, ["S01E02"]),
    ]
    assert collisions(assigned) == []


def test_executable_is_rejected():
    files = [{"name": "setup.exe", "path": "/tmp/setup.exe", "size": 10}]
    videos, _others, problem, disposition = prepare_videos(files)
    assert videos is None
    assert disposition == "reject"
    assert "executable" in problem


def test_no_video_is_rejected():
    files = [{"name": "readme.txt", "path": "/tmp/readme.txt", "size": 10}]
    videos, others, problem, disposition = prepare_videos(files)
    assert videos is None
    assert others == ["readme.txt"]
    assert disposition == "reject"
    assert problem == "no video files"


def test_missing_video_path_is_left():
    files = [{"name": "Show.S01E01.mkv", "path": "/definitely/missing/Show.S01E01.mkv", "size": 10}]
    videos, _others, problem, disposition = prepare_videos(files)
    assert videos is None
    assert disposition == "leave"
    assert "missing" in problem


def test_unreadable_video_is_rejected():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "broken.mkv"
        path.write_bytes(b"not a video")
        files = [{"name": "broken.mkv", "path": str(path), "size": path.stat().st_size}]
        videos, _others, problem, disposition = prepare_videos(files)
        assert videos is None
        assert disposition == "reject"
        assert "unreadable" in problem
