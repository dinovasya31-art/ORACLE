import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from oracle_ingest.catalog import (
    DownloadError,
    find_dataset,
    metadata_url_from_entry,
    save_json,
)


class CatalogTests(unittest.TestCase):
    def test_find_dataset_by_identifier(self):
        catalog = {"meta": [{"identifier": "A"}, {"identifier": "B", "title": "B"}]}
        self.assertEqual(find_dataset(catalog, "B")["title"], "B")

    def test_find_missing_dataset(self):
        with self.assertRaises(DownloadError):
            find_dataset({"meta": []}, "missing")

    def test_metadata_url_resolves_null_prefix(self):
        entry = {"link": "null/7710568760-RUBPNUBP/meta.json"}
        self.assertEqual(
            metadata_url_from_entry(entry),
            "https://budget.gov.ru/epbs/opendata/7710568760-RUBPNUBP/meta.json",
        )

    def test_metadata_url_accepts_absolute_link(self):
        url = "https://example.test/metadata.json"
        self.assertEqual(metadata_url_from_entry({"link": url}), url)

    def test_metadata_url_rejects_missing_link(self):
        with self.assertRaises(DownloadError):
            metadata_url_from_entry({})

    def test_save_json_creates_parent_and_utf8(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "data.json"
            save_json(path, {"название": "Россия"})
            self.assertIn("Россия", path.read_text(encoding="utf-8"))
            self.assertFalse(path.with_suffix(".json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
