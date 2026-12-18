"""Download the Russian budget portal open-data catalog and dataset metadata."""
from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path
from typing import Any

import requests
from requests import Response

CATALOG_URL = "https://budget.gov.ru/epbs/opendata/list.json"
DATASET_META_URL = "https://budget.gov.ru/epbs/opendata/{dataset_id}/meta.json"
USER_AGENT = "ORACLE-OpenBudget/0.1 (+https://github.com/dinovasya31-art/ORACLE)"
LOG = logging.getLogger("oracle_ingest")


class DownloadError(RuntimeError):
    """Raised when a source cannot be downloaded or validated."""


def get_json(url: str, *, session: requests.Session | None = None,
             attempts: int = 3, timeout: int = 45) -> Any:
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    client = session or requests.Session()
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            response: Response = client.get(url, headers=headers, timeout=timeout)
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
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    temporary.replace(path)


def load_catalog(*, session: requests.Session | None = None) -> dict[str, Any]:
    payload = get_json(CATALOG_URL, session=session)
    if not isinstance(payload, dict) or not isinstance(payload.get("meta"), list):
        raise DownloadError("Unexpected catalog schema: expected an object with meta[]")
    return payload


def find_dataset(catalog: dict[str, Any], dataset_id: str) -> dict[str, Any]:
    for item in catalog["meta"]:
        if isinstance(item, dict) and item.get("identifier") == dataset_id:
            return item
    raise DownloadError(f"Dataset {dataset_id!r} was not found in the catalog")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--dataset-id", help="Also download this dataset's metadata")
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    if args.attempts < 1:
        parser.error("--attempts must be at least 1")
    catalog = load_catalog()
    catalog_path = args.output_dir / "catalog.json"
    save_json(catalog_path, catalog)
    LOG.info("Saved catalog: %s (%d datasets)", catalog_path, len(catalog["meta"]))
    if args.dataset_id:
        entry = find_dataset(catalog, args.dataset_id)
        metadata_url = DATASET_META_URL.format(dataset_id=args.dataset_id)
        metadata = get_json(metadata_url, attempts=args.attempts)
        meta_path = args.output_dir / f"{args.dataset_id}.meta.json"
        save_json(meta_path, metadata)
        save_json(args.output_dir / f"{args.dataset_id}.catalog-entry.json", entry)
        LOG.info("Saved metadata for %s: %s", args.dataset_id, meta_path)


if __name__ == "__main__":
    main()
