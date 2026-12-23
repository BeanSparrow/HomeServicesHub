"""Member ids. Run from hub/: python -m unittest discover -s tests"""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB))


class MemberIds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)

    def app(self):
        with mock.patch.dict(os.environ, {"HSH_DATA_DIR": self.tmp.name}):
            from app import create_app
            return create_app()

    def test_a_deleted_members_id_is_never_reused(self):
        from app import pins
        with self.app().app_context():
            pins.create_user("Sam", "#2f6f5e", "1111", "1111")
            alex = pins.create_user("Alex", "#c2665b", "2222", "2222")
            pins.delete_user(alex)
            self.assertGreater(pins.create_user("Robin", "#445566", "3333", "3333"), alex)

    def test_existing_members_keep_their_id_and_pin(self):
        from app import db, pins
        old = Path(self.tmp.name) / "old"
        old.mkdir()
        shutil.copy(HUB / "migrations" / "001_init.sql", old)
        path = Path(self.tmp.name) / "hub.db"
        db.migrate(path, old)
        conn = sqlite3.connect(path)
        for i, name, pin in ((2, "Sam", "1111"), (5, "Alex", "2222")):
            conn.execute("INSERT INTO users VALUES (?, ?, '#2f6f5e', ?, '2026-01-01T00:00:00')", (i, name, pins.generate_password_hash(pin)))
        conn.commit()
        conn.close()
        app = self.app()
        self.assertEqual(Path(app.config["DB_PATH"]), path.resolve())
        with app.app_context():
            self.assertEqual([tuple(r) for r in db.get_db().execute("SELECT id, name FROM users ORDER BY id")], [(2, "Sam"), (5, "Alex")])
            self.assertEqual(pins.verify("2222", "test")[0]["id"], 5)
            self.assertEqual(pins.create_user("Robin", "#445566", "3333", "3333"), 6)


if __name__ == "__main__":
    unittest.main()
