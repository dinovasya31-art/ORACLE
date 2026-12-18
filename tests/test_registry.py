import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from oracle_ingest.catalog import DownloadError
from oracle_ingest.registry import download_registry, validate_page


def api_page(number, records=None):
    rows = records if records is not None else [{"info": {"code": str(number)}}]
    return {
        "pageNum": number,
        "pageSize": 100,
        "recordCount": 2,
        "pageCount": 2,
        "version": "test",
        "data": rows,
    }


class RegistryTests(unittest.TestCase):
    def test_validate_page_accepts_expected_envelope(self):
        self.assertEqual(validate_page(api_page(1), 1)["pageNum"], 1)

    def test_validate_page_rejects_wrong_page(self):
        with self.assertRaises(DownloadError):
            validate_page(api_page(2), 1)

    def test_validate_page_rejects_missing_data(self):
        with self.assertRaises(DownloadError):
            validate_page({"pageNum": 1}, 1)

    @patch("oracle_ingest.registry.fetch_page")
    def test_download_writes_each_api_envelope_as_jsonl(self, fetch_page):
        fetch_page.side_effect = [api_page(1), api_page(2)]
        with TemporaryDirectory() as directory:
            run_dir = download_registry(Path(directory), pause=0)
            lines = (run_dir / "pages.jsonl").read_text(encoding="utf-8").splitlines()
            manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[0])["pageNum"], 1)
            self.assertEqual(manifest["records_saved"], 2)
            self.assertTrue(manifest["complete"])


if __name__ == "__main__":
    unittest.main()
