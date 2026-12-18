"""Download the budget portal catalog and dataset passports."""
from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from requests import Response

CATALOG_URL = "https://budget.gov.ru/epbs/opendata/list.json"
OPENDATA_BASE_URL = "https://budget.gov.ru/epbs/opendata/"
USER_AGENT = "ORACLE-OpenBudget/0.2 (+https://github.com/dinovasya31-art/ORACLE)"
LOG = logging.getLogger("oracle_ingest")


class DownloadError(RuntimeError):
    """Raised when a source cannot be downloaded or validated."""


def get_json(url: str, *, params: dict[str, Any] | None = None,
             session: requests.Session | None = None,
             attempts: int = 3, timeout: int = 120) -> Any:
    """GET JSON with bounded retries for transient HTTP/network failures."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    client = session or requests.Session()
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            response: Response = client.get(
                url, params=params, headers=headers, timeout=timeout
            )
            response.raise_for_status()
            try:
                return response.json()
            except ValueError as exc:
                raise DownloadError(f"Source returned invalid JSON: {url}") from exc
        except (requests.RequestException, DownloadError) as exc:
            last_error = exc
            if attempt < attempts:
                delay = min(2 ** (attempt - 1), 8)
                LOG.warning("Request failed (%s/%s): %s; retry in %ss",
                            attempt, attempts, exc, delay)
                time.sleep(delay)
    raise DownloadError(f"Could not download {url}: {last_error}") from last_error


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def load_catalog(*, session: requests.Session | None = None,
                 attempts: int = 3) -> dict[str, Any]:
    payload = get_json(CATALOG_URL, session=session, attempts=attempts)
    if not isinstance(payload, dict) or not isinstance(payload.get("meta"), list):
        raise DownloadError("Unexpected catalog schema: expected an object with meta[]")
    return payload


def find_dataset(catalog: dict[str, Any], dataset_id: str) -> dict[str, Any]:
    for item in catalog["meta"]:
        if isinstance(item, dict) and item.get("identifier") == dataset_id:
            return item
    raise DownloadError(f"Dataset {dataset_id!r} was not found in the catalog")


def metadata_url_from_entry(entry: dict[str, Any]) -> str:
    """Resolve the passport URL from the catalog's link field."""
    link = entry.get("link")
    if not isinstance(link, str) or not link.strip():
        raise DownloadError("Dataset catalog entry has no usable 'link' field")
    if link.startswith(("https://", "http://")):
        return link
    return urljoin(OPENDATA_BASE_URL, link.removeprefix("null/"))


def load_dataset_metadata(dataset_id: str, *, catalog: dict[str, Any] | None = None,
                          session: requests.Session | None = None,
                          attempts: int = 3) -> tuple[dict[str, Any], dict[str, Any]]:
    current_catalog = catalog or load_catalog(session=session, attempts=attempts)
    entry = find_dataset(current_catalog, dataset_id)
    passport = get_json(
        metadata_url_from_entry(entry), session=session, attempts=attempts
    )
    if not isinstance(passport, dict):
        raise DownloadError(f"Unexpected metadata schema for {dataset_id}")
    returned_id = passport.get("identifier")
    if returned_id and returned_id != dataset_id:
        raise DownloadError(
            f"Passport identifier mismatch: expected {dataset_id}, got {returned_id}"
        )
    return entry, passport


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--dataset-id", help="Also download this dataset's metadata")
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    if args.attempts < 1:
        parser.error("--attempts must be at least 1")

    catalog = load_catalog(attempts=args.attempts)
    catalog_path = args.output_dir / "catalog.json"
    save_json(catalog_path, catalog)
    LOG.info("Saved catalog: %s (%d datasets)", catalog_path, len(catalog["meta"]))

    if args.dataset_id:
        entry, passport = load_dataset_metadata(
            args.dataset_id, catalog=catalog, attempts=args.attempts
        )
        save_json(args.output_dir / f"{args.dataset_id}.meta.json", passport)
        save_json(args.output_dir / f"{args.dataset_id}.catalog-entry.json", entry)
        LOG.info("Saved passport for %s", args.dataset_id)


if __name__ == "__main__":
    main()
