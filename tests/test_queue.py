from app.workflows.queue import (
    group_waiting,
    is_waiting,
    leftover_waiting,
    queue_status_messages,
    waiting_counts,
)


def test_waiting_states():
    assert is_waiting({"trackedDownloadState": "importPending"})
    assert is_waiting({"trackedDownloadState": "importBlocked"})
    assert not is_waiting({"trackedDownloadState": "downloading"})
    assert not is_waiting({"trackedDownloadState": "importing"})


def test_season_pack_groups_by_download_id():
    records = [
        {
            "id": 1,
            "downloadId": "abc",
            "trackedDownloadState": "importPending",
            "title": "Show.S01.Pack",
            "episodeId": 11,
            "outputPath": "/data/tv/pack",
        },
        {
            "id": 2,
            "downloadId": "abc",
            "trackedDownloadState": "importPending",
            "title": "Show.S01.Pack",
            "episodeId": 12,
            "outputPath": "/data/tv/pack",
        },
        {
            "id": 3,
            "downloadId": "zzz",
            "trackedDownloadState": "downloading",
            "title": "Other",
        },
    ]
    groups = group_waiting(records, "sonarr")
    assert len(groups) == 1
    assert groups[0]["download_id"] == "abc"
    assert [item["id"] for item in groups[0]["items"]] == [1, 2]


def test_leftover_waiting_keeps_same_download_after_import():
    group = {
        "download_id": "abc",
        "output_path": "/data/tv/pack",
    }
    records = [
        {
            "id": 1,
            "downloadId": "abc",
            "trackedDownloadState": "importPending",
            "statusMessages": [{
                "messages": [
                    "Episode file already imported at 12/25/2026 20:57:05",
                    "Single episode file contains all episodes in seasons. Review file name or manually import",
                ]
            }],
        },
        {
            "id": 2,
            "downloadId": "abc",
            "trackedDownloadState": "importPending",
        },
        {
            "id": 3,
            "downloadId": "zzz",
            "trackedDownloadState": "importPending",
        },
        {
            "id": 4,
            "downloadId": "abc",
            "trackedDownloadState": "imported",
        },
    ]
    leftover = leftover_waiting(records, group)
    assert [item["id"] for item in leftover] == [1, 2]
    messages = queue_status_messages(leftover)
    assert "Episode file already imported at 12/25/2026 20:57:05" in messages
    assert "Single episode file contains all episodes in seasons. Review file name or manually import" in messages


def test_waiting_counts_cover_both_arrs():
    sonarr = [{"id": 1, "downloadId": "a", "trackedDownloadState": "importBlocked"}]
    radarr = [
        {"id": 2, "downloadId": "b", "trackedDownloadState": "importPending"},
        {"id": 3, "downloadId": "c", "trackedDownloadState": "downloading"},
    ]
    counts = waiting_counts(sonarr, radarr)
    assert counts == {"sonarr": 1, "radarr": 1, "total": 2}
