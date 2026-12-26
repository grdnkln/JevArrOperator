"""Radarr API v3 client."""

from __future__ import annotations

from typing import Any

from app.arr.client import ArrClient


class Radarr(ArrClient):
    def __init__(self, base: str, api_key: str):
        super().__init__(base, api_key, "Radarr")

    def queue(self) -> list[dict]:
        return self.queue_all(includeMovie=True)

    def manual_import(
        self,
        *,
        download_id: str | None = None,
        folder: str | None = None,
        movie_id: int | None = None,
        filter_existing: bool = False,
    ) -> list[dict]:
        params: dict[str, Any] = {"filterExistingFiles": str(filter_existing).lower()}
        if download_id:
            params["downloadId"] = download_id
        if folder:
            params["folder"] = folder
        if movie_id:
            params["movieId"] = movie_id
        return self.get("manualimport", timeout=120, **params) or []

    def movie(self, movie_id: int) -> dict:
        return self.get(f"movie/{movie_id}")

    def movie_file(self, file_id: int) -> dict:
        return self.get(f"moviefile/{file_id}")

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

    def search_movies(self, movie_ids: list[int]) -> dict:
        return self.post("command", {"name": "MoviesSearch", "movieIds": movie_ids})
