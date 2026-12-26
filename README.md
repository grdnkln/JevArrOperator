# JevArrOperator

Sidecar that watches Sonarr and Radarr, uses Jev to decide what a waiting download actually is, and then either performs Interactive Import or blocklists the release and searches again.

The first workflow is **Assess activity queue**. It looks at queue items in `importPending` and `importBlocked` (“Waiting to import”). Jobs run only when started from the Web UI. A scheduler stub is present for later automatic runs.

## What it does

For each waiting download it:

1. Groups queue rows by `downloadId` so a season pack is one operation.
2. Loads Interactive Import candidates from Sonarr or Radarr.
3. Probes the files with ffprobe/ffmpeg.
4. Rejects executables, unreadable video, samples, wrong titles, and downloads with no English audio or subtitles.
5. Asks Jev to map episode files, including title matching when the filename number is not the Sonarr number.
6. Imports a confirmed map with `ManualImport` and `importMode: copy`.
7. If the download is no good, removes it from the queue with blocklist and asks the Arr to search again.
8. Leaves the item in the queue when probing fails, Jev fails, or the episode map cannot be confirmed.

Decisions and actions are stored in SQLite under `/config` and shown in the admin UI. Each high-level action expands to the full operation log, including Jev answers.

The container uses `/config` and `/data` the same way Sonarr and Radarr do. Compose bind-mounts the host config and data paths onto those locations.

## Run locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

The container always uses `/config` and `/data`.

## Docker

```bash
docker compose up --build
```

The container listens on port 8787. It expects:

- `/config` for the SQLite database and logs
- `/data` for media and download files
- `SONARR_URL=http://sonarr:8989/sonarr`
- `RADARR_URL=http://radarr:7878/radarr`
- `SONARR_API_KEY`, `RADARR_API_KEY`, and `JEV_API_KEY`

## Adding later workflows

Register a new job in `app/jobs/registry.py` with an id, title, and `run(ctx)` function. The runner, history, live log, and UI pick it up from that registry. Keep heuristic questions in `app/jev/` so later decision-making can reuse the same Jev client and logging.
