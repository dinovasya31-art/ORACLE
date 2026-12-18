"""Paginated downloader for the RUBPNUBP public registry API.

The API returns nested organization cards. This downloader preserves each
complete page envelope as JSON Lines; it does not flatten or reinterpret fields.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .catalog import DownloadError, get_json, save_json

DATASET_ID = "7710568760-RUBPNUBP"
API_URL = f"https://budget.gov.ru/epbs/opendata-api/{DATASET_ID}/data"
LOG = logging.getLogger("oracle_ingest.registry")


def validate_page(payload: Any, requested_page: int) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise DownloadError("RUBPNUBP API response must be a JSON object")
    required = ("data", "pageNum", "pageSize", "recordCount", "pageCount")
    missing = [key for key in required if key not in payload]
    if missing:
        raise DownloadError(f"RUBPNUBP response is missing fields: {', '.join(missing)}")
    if not isinstance(payload["data"], list):
        raise DownloadError("RUBPNUBP response field 'data' must be a list")
    for key in ("pageNum", "pageSize", "recordCount", "pageCount"):
        if not isinstance(payload[key], int) or isinstance(payload[key], bool):
            raise DownloadError(f"RUBPNUBP response field {key!r} must be an integer")
    if payload["pageNum"] != requested_page:
        raise DownloadError(
            f"API returned page {payload['pageNum']} for requested page {requested_page}"
        )
    if payload["pageSize"] < 1 or payload["recordCount"] < 0 or payload["pageCount"] < 0:
        raise DownloadError("RUBPNUBP response contains invalid pagination values")
    if payload["pageCount"] and payload["pageNum"] > payload["pageCount"]:
        raise DownloadError("API returned a page number beyond pageCount")
    if payload["recordCount"] and not payload["data"]:
        raise DownloadError("API returned an empty page while recordCount is non-zero")
    return payload


def fetch_page(page: int, *, page_size: int = 100, attempts: int = 3,
               session=None) -> dict[str, Any]:
    if page < 1:
        raise ValueError("page must be >= 1")
    if page_size < 1 or page_size > 100:
        raise ValueError("page_size must be between 1 and 100 (verified API limit)")
    payload = get_json(
        API_URL,
        params={"page": page, "pageSize": page_size},
        session=session,
        attempts=attempts,
        timeout=120,
    )
    return validate_page(payload, page)


def download_registry(output_dir: Path, *, page_size: int = 100,
                      attempts: int = 3, pause: float = 0.5,
                      max_pages: int | None = None) -> Path:
    """Download pages into a timestamped run directory and return its path."""
    if pause < 0:
        raise ValueError("pause must be >= 0")
    first = fetch_page(1, page_size=page_size, attempts=attempts)
    page_count = first["pageCount"]
    if page_count < 1 and first["recordCount"] > 0:
        page_count = math.ceil(first["recordCount"] / first["pageSize"])
    pages_to_fetch = min(page_count, max_pages) if max_pages else page_count

    started = datetime.now(timezone.utc)
    run_name = started.strftime("%Y%m%dT%H%M%S%fZ")
    run_dir = output_dir / DATASET_ID / run_name
    run_dir.mkdir(parents=True, exist_ok=False)
    pages_path = run_dir / "pages.jsonl"
    manifest_path = run_dir / "manifest.json"
    manifest: dict[str, Any] = {
        "dataset_id": DATASET_ID,
        "api_url": API_URL,
        "started_at": started.isoformat(),
        "finished_at": None,
        "requested_page_size": page_size,
        "reported_page_size": first["pageSize"],
        "reported_record_count": first["recordCount"],
        "reported_page_count": page_count,
        "pages_saved": 0,
        "records_saved": 0,
        "complete": False,
        "format": "JSON Lines; one original API response envelope per line",
    }
    save_json(manifest_path, manifest)

    with pages_path.open("w", encoding="utf-8") as stream:
        for page_number in range(1, pages_to_fetch + 1):
            payload = first if page_number == 1 else fetch_page(
                page_number, page_size=page_size, attempts=attempts
            )
            if payload["recordCount"] != first["recordCount"]:
                raise DownloadError("recordCount changed during download; run is incomplete")
            stream.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
            stream.flush()
            manifest["pages_saved"] += 1
            manifest["records_saved"] += len(payload["data"])
            save_json(manifest_path, manifest)
            LOG.info(
                "Page %d/%d: %d records (total saved: %d)",
                page_number, pages_to_fetch, len(payload["data"]),
                manifest["records_saved"],
            )
            if page_number < pages_to_fetch and pause:
                time.sleep(pause)

    manifest["complete"] = (
        pages_to_fetch == page_count
        and manifest["records_saved"] == manifest["reported_record_count"]
    )
    if pages_to_fetch == page_count and not manifest["complete"]:
        raise DownloadError(
            "Downloaded record count does not match API recordCount; run is incomplete"
        )
    manifest["finished_at"] = datetime.now(timezone.utc).isoformat()
    save_json(manifest_path, manifest)
    LOG.info("Saved registry run to %s", run_dir)
    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--page-size", type=int, default=100)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--pause", type=float, default=0.5,
                        help="Delay between API requests in seconds")
    parser.add_argument("--max-pages", type=int,
                        help="Optional page limit for a partial test run")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    if args.max_pages is not None and args.max_pages < 1:
        parser.error("--max-pages must be >= 1")
    run_dir = download_registry(
        args.output_dir,
        page_size=args.page_size,
        attempts=args.attempts,
        pause=args.pause,
        max_pages=args.max_pages,
    )
    print(run_dir)


if __name__ == "__main__":
    main()
