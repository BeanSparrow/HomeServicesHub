"""Storage on the Admin page. Run from hub/: python -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

GB = 1024 ** 3


class Storage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        with mock.patch.dict(os.environ, {"HSH_DATA_DIR": self.tmp.name}):
            from app import create_app
            self.app = create_app()
        from app import admin, registry
        self.admin, self.registry = admin, registry
        self.mod = {"id": "life", "path": "/life/", "online": True, "url": "http://life:5000", "manifest": {"name": "Our Life"}}

    def rows(self, storage, own=(100 * GB, 40 * GB, 60 * GB)):
        with self.app.app_context(), mock.patch.object(self.admin.shutil, "disk_usage", return_value=mock.Mock(total=own[0], used=own[1], free=own[2])):
            return self.admin.storage_rows([self.mod], {"life": {"storage": storage, "links": []}})

    def test_same_disk_is_one_row(self):
        rows = self.rows({"used": 5 * GB, "free": 60 * GB, "total": 100 * GB, "note": "9 photos"})
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["percent"], rows[0]["state"], rows[0]["modules"][0]["name"]), (40, "", "Our Life"))

    def test_another_drive_gets_its_own_row_and_warning(self):
        rows = self.rows({"used": 5 * GB, "free": 6 * GB, "total": 2000 * GB, "note": ""})
        self.assertEqual([(r["name"], r["state"]) for r in rows], [("This server", ""), ("Our Life drive", "warn")])

    def test_modules_without_the_endpoint_change_nothing(self):
        self.assertEqual(self.rows(None)[0]["modules"], [])

    def test_module_answers_are_cleaned(self):
        clean = self.registry._clean_admin
        self.assertEqual(clean("nonsense", self.mod), {"storage": None, "links": []})
        self.assertIsNone(clean({"storage": {"used": "x", "free": 1, "total": 2}}, self.mod)["storage"])
        links = clean({"links": [{"text": "ok", "path": "admin"}, {"text": "bad", "path": "https://example.com"}, {"text": "up", "path": "//example.com"}]}, self.mod)["links"]
        self.assertEqual([x["url"] for x in links], ["/life/admin", "/life/example.com"])

    def test_admin_page_shows_it(self):
        info = {"life": {"storage": {"used": 5 * GB, "free": 6 * GB, "total": 2000 * GB, "note": "9 photos"}, "links": [{"text": "Reopen a locked page", "url": "/life/admin"}]}}
        c = self.app.test_client()
        c.post("/admin/setup", data={"name": "Sam", "color": "#2f6f5e", "pin": "1234", "pin2": "1234"})
        module = {**self.registry.poll_module({"id": "life", "path": "/life/", "url": "x", "enabled": False, "placement": "dashboard"}, 1)}
        with mock.patch.object(self.registry, "snapshot", return_value={"modules": [module]}), mock.patch.object(self.registry, "admin_info", return_value=info):
            page = c.get("/admin/").text
        for text in ("Storage", "This server", "6.0 GB free of 2.0 TB", "9 photos", "5.0 GB", 'href="/life/admin"'):
            self.assertIn(text, page)


if __name__ == "__main__":
    unittest.main()
