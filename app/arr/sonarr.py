"""Sonarr API v3 client."""

from __future__ import annotations

from typing import Any

from app.arr.client import ArrClient


class Sonarr(ArrClient):
    def __init__(self, base: str, api_key: str):
        super().__init__(base, api_key, "Sonarr")

    def queue(self) -> list[dict]:
        return self.queue_all(includeSeries=True, includeEpisode=True)

    def manual_import(
        self,
        *,
        download_id: str | None = None,
        folder: str | None = None,
        series_id: int | None = None,
        filter_existing: bool = False,
    ) -> list[dict]:
        params: dict[str, Any] = {"filterExistingFiles": str(filter_existing).lower()}
        if download_id:
            params["downloadId"] = download_id
        if folder:
            params["folder"] = folder
        if series_id:
            params["seriesId"] = series_id
        return self.get("manualimport", timeout=120, **params) or []

    def series(self, series_id: int) -> dict:
        return self.get(f"series/{series_id}")

    def episodes(self, series_id: int) -> list[dict]:
        return self.get("episode", seriesId=series_id) or []

    def episode_files(self, series_id: int) -> list[dict]:
        return self.get("episodefile", seriesId=series_id) or []

    def quality_definitions(self) -> list[dict]:
        return self.get("qualitydefinition") or []

    def languages(self) -> list[dict]:
        return self.get("language") or []

    def media_management(self) -> dict:
        return self.get("config/mediamanagement") or {}

    def manual_import_command(self, files: list[dict], import_mode: str = "copy") -> dict:
        return self.post("command", {"name": "ManualImport", "importMode": import_mode, "files": files})

    def remove_queue(self, queue_id: int, *, blocklist: bool = True, remove_from_client: bool = True) -> None:
        self.delete(
            f"queue/{queue_id}",
            removeFromClient=str(remove_from_client).lower(),
            blocklist=str(blocklist).lower(),
        )

    def search_episodes(self, episode_ids: list[int]) -> dict:
        return self.post("command", {"name": "EpisodeSearch", "episodeIds": episode_ids})

    def search_season(self, series_id: int, season_number: int) -> dict:
        return self.post(
            "command",
            {"name": "SeasonSearch", "seriesId": series_id, "seasonNumber": season_number},
        )

    def search_series(self, series_id: int) -> dict:
        return self.post("command", {"name": "SeriesSearch", "seriesId": series_id})
