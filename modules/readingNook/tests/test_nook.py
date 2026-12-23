"""Reading Nook tests: dates and status, covers, search, requests, contract, AI tools.

Open Library and Discord are faked at the HTTP layer, so nothing leaves this computer.
Run from modules/readingNook/:  python -m unittest discover -s tests -v
"""
import io
import json
import logging
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import requests
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import books, covers, create_app, openlibrary, sorting, suggestions  # noqa: E402

HOOK = "https://discord.com/api/webhooks/123456/test-token_abc"


def picture(color=(30, 90, 160), size=(400, 600), fmt="PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt)
    return buf.getvalue()


class Answer:
    def __init__(self, status=200, body=None, content=b""):
        self.status_code, self._body, self._content = status, body, content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self._body

    def iter_content(self, _size):
        yield self._content

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


SEARCH = {"docs": [
    {"key": "/works/OL1W", "title": "Study Guide", "author_name": ["Someone"]},
    {"key": "/works/OL2W", "title": "The Night Circus", "author_name": ["Erin Morgenstern"], "first_publish_year": 2011,
     "cover_i": 77, "number_of_pages_median": 512},
    {"key": "bad", "title": "Broken entry"},
]}


class NookCase(unittest.TestCase):
    env = {}

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        with mock.patch.dict(os.environ, {"HSH_DATA_DIR": self.dir.name, "NOOK_NAME": "Test Nook", "DISCORD_WEBHOOK_URL": HOOK, **self.env}):
            self.app = create_app()
        self.c = self.app.test_client()
        openlibrary._cache.clear()
        # Any unexpected call to the internet fails the test.
        self.http_get = self.patch("app.openlibrary.requests.get", side_effect=AssertionError("unexpected GET"))
        self.http_post = self.patch("app.notify.requests.post", side_effect=AssertionError("unexpected POST"))

    def patch(self, name, **kw):
        p = mock.patch(name, **kw)
        self.addCleanup(p.stop)
        return p.start()

    def tearDown(self):
        self.dir.cleanup()
        logging.disable(logging.NOTSET)

    def add(self, title="Circe", author="Madeline Miller", code=201, **kw):
        r = self.c.post("/api/books", json={"title": title, "author": author, **kw})
        self.assertEqual(r.status_code, code, r.text)
        return r.json

    def change(self, book, code=200, **kw):
        r = self.c.patch(f"/api/books/{book['id']}", json=kw)
        self.assertEqual(r.status_code, code, r.text)
        return r.json

    def files(self):
        return list((Path(self.dir.name) / "covers").iterdir())


class Reading(NookCase):
    def test_dates_move_the_book(self):
        b = self.add()
        self.assertEqual(b["status"], "want")
        b = self.change(b, started="2025-01-02")
        self.assertEqual(b["status"], "reading")
        b = self.change(b, finished="2025-01-09")
        self.assertEqual(b["status"], "finished")
        b = self.change(b, finished=None)
        self.assertEqual((b["status"], b["started"]), ("reading", "2025-01-02"))
        b = self.change(b, started=None)
        self.assertEqual(b["status"], "want")

    def test_read_but_date_forgotten(self):
        b = self.add(status="finished")
        self.assertEqual((b["status"], b["finished"]), ("finished", None))
        b = self.change(b, finished="2019")
        b = self.change(b, finished=None, status="finished")
        self.assertEqual((b["status"], b["finished"]), ("finished", None))

    def test_back_to_the_pile_clears_dates(self):
        b = self.add(started="2025-01-02", finished="2025-01-09")
        b = self.change(b, status="want")
        self.assertEqual((b["started"], b["finished"]), (None, None))

    def test_partial_dates_compare_as_far_as_known(self):
        self.add(title="A", started="2025-06-10", finished="2025")
        self.add(title="B", started="2025-06-10", finished="2025-06")
        self.add(title="C", started="2025-06-10", finished="2025-05", code=400)
        self.add(title="D", started="2025-06-10", finished="2024", code=400)

    def test_bad_dates(self):
        future = (date.today() + timedelta(days=3)).isoformat()
        for bad in ("2025-02-30", "2025-13", "yesterday", "1066", future, 2025, "2025-1-1"):
            self.add(finished=bad, code=400)

    def test_rating_and_review(self):
        b = self.add(status="finished")
        self.assertEqual(self.change(b, rating=4.5)["rating"], 4.5)
        for bad in (0.25, 5.5, -1, "five", True):
            self.change(b, code=400, rating=bad)
        self.assertIsNone(self.change(b, rating=0)["rating"])
        text = "Line one\n\nLine <b>two</b>"
        self.assertEqual(self.change(b, review=text + "\r\n")["review"], text)

    def test_failed_change_changes_nothing(self):
        b = self.add(started="2025-06-10")
        self.change(b, code=400, review="kept?", finished="2025-01-01")
        self.assertEqual(self.c.get("/api/books").json[0]["review"], "")

    def test_duplicates_point_to_the_existing_book(self):
        b = self.add(ol_key="OL9W")
        self.assertEqual(self.add(title="circe", author="madeline miller", code=409)["book"]["id"], b["id"])
        self.add(title="Circe (special edition)", ol_key="OL9W", code=409)

    def test_remove_and_undo(self):
        b = self.add(review="Loved it", status="finished")
        self.assertEqual(self.c.delete(f"/api/books/{b['id']}").status_code, 200)
        self.assertEqual(self.c.get("/api/books").json, [])
        self.change(b, code=404, rating=1)
        self.assertEqual(self.c.post(f"/api/books/{b['id']}/restore").json["review"], "Loved it")

    def test_input_checks(self):
        self.add(title="  ", code=400)
        self.add(title=["x"], code=400)
        self.add(ol_key="../../etc", code=400)
        self.add(pages="lots", code=400)
        self.assertEqual(self.c.post("/api/books", data="nope").status_code, 400)

    def test_sort_keys(self):
        self.assertEqual(books.title_key("The Night Circus"), "night circus")
        self.assertEqual(books.title_key("A Court of Thorns"), "court of thorns")
        self.assertEqual(books.title_key("Anathem"), "anathem")
        self.assertEqual(books.author_key("Ursula K. Le Guin"), "le guin, ursula k.")
        self.assertEqual(books.author_key("Kurt Vonnegut Jr."), "vonnegut, kurt")
        self.assertEqual(books.author_key("Daphne du Maurier, Someone Else"), "du maurier, daphne")
        self.assertEqual(books.author_key("Homer"), "homer")
        self.assertEqual(books.author_key(""), "")


class Covers(NookCase):
    def upload(self, book, raw):
        return self.c.post(f"/api/books/{book['id']}/cover", data={"file": (io.BytesIO(raw), "x.png")})

    def test_upload_resizes_and_colours_the_spine(self):
        b = self.add()
        r = self.upload(b, picture(size=(2000, 3000)))
        self.assertEqual(r.status_code, 200)
        self.assertRegex(r.json["spine"], "^#[0-3].[4-7].[89a].$")      # still the cover's blue
        got = self.c.get(f"/covers/{r.json['cover']}")
        self.assertEqual(got.mimetype, "image/jpeg")
        self.assertLessEqual(Image.open(io.BytesIO(got.data)).height, 960)
        got.close()

    def test_old_cover_file_is_cleaned_up(self):
        b = self.add()
        self.upload(b, picture())
        self.upload(b, picture((200, 30, 30)))
        self.assertEqual(len(self.files()), 1)
        self.assertIsNone(self.c.delete(f"/api/books/{b['id']}/cover").json["cover"])
        self.assertEqual(self.files(), [])

    def test_shared_cover_file_is_kept(self):
        a, b = self.add(), self.add(title="Other")
        self.upload(a, picture()), self.upload(b, picture())
        self.c.delete(f"/api/books/{a['id']}/cover")
        self.assertEqual(len(self.files()), 1)

    def test_rejects_what_is_not_a_picture(self):
        b = self.add()
        for raw in (b"<script>alert(1)</script>", b"", picture()[:200], picture(size=(1, 1))):
            self.assertEqual(self.upload(b, raw).status_code, 400)
        self.assertEqual(self.files(), [])

    def test_ink_is_readable_on_any_cover(self):
        for rgb in ((255, 255, 255), (0, 0, 0), (128, 128, 128), (118, 118, 118), (0, 140, 140), (250, 220, 40), (200, 30, 60)):
            look = covers.colours(Image.new("RGB", (100, 150), rgb))
            self.assertGreaterEqual(covers.contrast(look["spine"], look["ink"]), 4.5, rgb)

    def test_paths_cannot_escape(self):
        self.assertEqual(self.c.get("/covers/..%2fnook.db").status_code, 404)

    def test_from_the_catalog(self):
        b = self.add()
        self.http_get.side_effect = None
        self.http_get.return_value = Answer(content=picture())
        self.assertIsNotNone(self.c.post(f"/api/books/{b['id']}/cover", json={"cover_id": 77}).json["cover"])
        self.assertIn("/b/id/77-L.jpg", self.http_get.call_args.args[0])
        for bad in ("77", "http://evil", -1, True, None):
            self.assertEqual(self.c.post(f"/api/books/{b['id']}/cover", json={"cover_id": bad}).status_code, 400)


class Search(NookCase):
    def test_results_and_cache(self):
        self.http_get.side_effect = None
        self.http_get.return_value = Answer(body=SEARCH)
        found = self.c.get("/api/search?q=night circus").json
        self.assertEqual([b["title"] for b in found], ["The Night Circus", "Study Guide"])   # covers first
        self.assertEqual((found[0]["ol_key"], found[0]["pages"], found[0]["cover_id"]), ("OL2W", 512, 77))
        self.c.get("/api/search?q=Night  Circus")
        self.assertEqual(self.http_get.call_count, 1)

    def test_catalog_down(self):
        self.http_get.side_effect = requests.ConnectionError("no route")
        r = self.c.get("/api/search?q=circe")
        self.assertEqual(r.status_code, 502)
        self.assertIn("catalog", r.json["error"])

    def test_cover_choices(self):
        b = self.add(ol_key="OL2W")
        self.http_get.side_effect = None
        self.http_get.return_value = Answer(body={"entries": [{"covers": [5]}, {"covers": [6, 7], "languages": [{"key": "/languages/eng"}]}, {"covers": [-1]}, {}]})
        self.assertEqual(self.c.get(f"/api/books/{b['id']}/covers").json, [6, 5])


class Requests(NookCase):
    def test_request_reaches_discord_and_is_remembered(self):
        b = self.add(title="@everyone Party", pages=300)
        self.http_post.side_effect = None
        self.http_post.return_value = Answer(200, {})
        r = self.c.post(f"/api/books/{b['id']}/request", base_url="http://hub.test", headers={"X-Forwarded-Prefix": "/nook"})
        self.assertIsNotNone(r.json["requested_at"])
        sent = self.http_post.call_args.kwargs["json"]
        self.assertEqual(sent["allowed_mentions"], {"parse": []})
        self.assertEqual(sent["embeds"][0]["url"], f"http://hub.test/nook/#book-{b['id']}")
        self.assertIn("300 pages", sent["embeds"][0]["description"])
        self.assertEqual(self.c.get("/api/alerts").json[0]["link"], f"#book-{b['id']}")
        self.assertIsNotNone(self.c.post(f"/api/books/{b['id']}/ready").json["ready_at"])
        self.assertEqual(self.c.get("/api/alerts").json, [])

    def test_cover_goes_along(self):
        b = self.add()
        self.c.post(f"/api/books/{b['id']}/cover", data={"file": (io.BytesIO(picture()), "x.png")})
        self.http_post.side_effect = None
        self.http_post.return_value = Answer(200, {})
        self.c.post(f"/api/books/{b['id']}/request")
        kw = self.http_post.call_args.kwargs
        self.assertEqual(json.loads(kw["data"]["payload_json"])["embeds"][0]["thumbnail"]["url"], "attachment://cover.jpg")
        self.assertIn("files[0]", kw["files"])

    def test_not_marked_unless_delivered(self):
        b = self.add()
        for outcome in (requests.ConnectionError(HOOK), Answer(404), Answer(429, {}), Answer(500)):
            self.http_post.side_effect = [outcome]
            r = self.c.post(f"/api/books/{b['id']}/request")
            self.assertEqual(r.status_code, 502)
            self.assertNotIn("test-token", r.text)
        self.assertIsNone(self.c.get("/api/books").json[0]["requested_at"])

    def test_webhook_is_never_logged(self):
        logging.disable(logging.NOTSET)
        b = self.add()
        self.http_post.side_effect = requests.ConnectionError(f"failed: {HOOK}")
        with self.assertLogs("app.notify") as logs:
            self.c.post(f"/api/books/{b['id']}/request")
        self.assertNotIn("test-token", " ".join(logs.output))

    def test_setup_problems_are_explained(self):
        b = self.add()
        for value in ("", "https://evil.example/api/webhooks/1/x", "https://discord.com.evil.example/api/webhooks/1/x"):
            self.app.config["DISCORD_WEBHOOK_URL"] = value
            r = self.c.post(f"/api/books/{b['id']}/request")
            self.assertEqual(r.status_code, 503)
            self.assertIn("DISCORD_WEBHOOK_URL", r.json["error"])

    def test_only_books_up_next(self):
        self.assertEqual(self.c.post(f"/api/books/{self.add(status='finished')['id']}/request").status_code, 400)


class Contract(NookCase):
    def test_endpoints_work_empty_and_offline(self):
        self.assertEqual(self.c.get("/api/health").json["status"], "ok")
        self.assertEqual(self.c.get("/api/manifest").json["name"], "Test Nook")
        w = self.c.get("/api/widget").json
        self.assertEqual((w["type"], w["items"]), ("list", []))
        self.assertEqual(self.c.get("/api/alerts").json, [])

    def test_widget(self):
        self.add(title="Now", started="2025-01-01")
        self.add(title="Old", finished="2019")
        self.add(title="New", finished=date.today().isoformat())
        items = self.c.get("/api/widget").json["items"]
        self.assertEqual([i["text"] for i in items], ["Now", "1 read this year"])
        self.assertEqual(items[1]["meta"], "2 in all")

    def test_pages_render_and_escape(self):
        self.add(title="</script><script>alert(1)</script>", author="<i>x</i>", status="finished", rating=5)
        for path in ("/", "/next"):
            r = self.c.get(path, headers={"X-Forwarded-Prefix": "/nook"})
            self.assertEqual(r.status_code, 200)
            self.assertNotIn("<script>alert(1)", r.text)
            self.assertNotIn("<i>x</i>", r.text)
            self.assertIn('data-base="/nook/"', r.text)

    def test_favourite_authors(self):
        shelf = [{"author": a, "status": s, "rating": r} for a, s, r in
                 [("Meh Writer", "finished", 2), ("Good Writer, Co Author", "finished", 4), ("Best Writer", "finished", 5), ("Unread", "want", None)]]
        got = suggestions.favourite_authors(shelf)
        self.assertEqual([a["name"] for a in got], ["Best Writer", "Good Writer"])
        self.assertEqual(got[0]["url"], "https://www.literature-map.com/best+writer")

    def test_data_survives_a_restart(self):
        self.add()
        with mock.patch.dict(os.environ, {"HSH_DATA_DIR": self.dir.name}):
            self.assertEqual(len(create_app().test_client().get("/api/books").json), 1)


class Tools(NookCase):
    def call(self, name, code=200, **args):
        r = self.c.post(f"/api/tools/{name}", json={"args": args, "context": {"client": "test"}})
        self.assertEqual(r.status_code, code, r.text)
        return r.json.get("result") or r.json

    def test_hidden_from_the_lan(self):
        self.assertEqual(self.c.get("/api/tools", headers={"X-Forwarded-For": "192.168.1.9"}).status_code, 404)
        self.assertEqual({t["name"]: t["tier"] for t in self.c.get("/api/tools").json},
                         {"list_books": "read", "add_book": "write", "update_book": "write"})

    def test_add_looks_the_book_up(self):
        self.http_get.side_effect = lambda url, **kw: Answer(body=SEARCH) if "search" in url else Answer(content=picture())
        got = self.call("add_book", title="night circus", finished="2025-05")
        self.assertEqual((got["added"]["title"], got["added"]["pages"], got["added"]["status"]), ("The Night Circus", 512, "finished"))
        self.assertNotIn("note", got)
        self.assertEqual(len(self.files()), 1)
        self.call("add_book", title="night circus", code=400)

    def test_add_works_offline(self):
        self.http_get.side_effect = requests.ConnectionError()
        got = self.call("add_book", title="My Diary")
        self.assertEqual(got["added"]["title"], "My Diary")
        self.assertIn("note", got)

    def test_update_and_list(self):
        self.add(title="The Hobbit"), self.add(title="Hobbit Tales")
        self.assertEqual(self.call("update_book", book="hobbit", rating=4, finished="2020")["updated"]["title"], "The Hobbit")
        self.call("update_book", book="nothing like it", rating=4, code=404)
        self.call("update_book", book="hob", rating=4, code=400)          # two match
        got = self.call("list_books", status="finished")
        self.assertEqual((got["matches"], got["totals"]["books"]), (1, 1))


class Sorting(NookCase):
    def pile(self, picture_=False, **kw):
        db = books.connect(self.app.config["DB_PATH"])
        self.addCleanup(db.close)
        look = covers.save(picture(), self.app.config["COVERS_DIR"]) if picture_ else None
        self.added = sorting.put(db, {"title": "The Hobbit", "author": "J.R.R. Tolkien", "loaded": "2024-01-10", **kw}, look)
        return sorting.waiting(db)[0] if self.added else None

    def sort(self, item, code=200, **body):
        r = self.c.post(f"/api/sort/{item['id']}", json=body)
        self.assertEqual(r.status_code, code, r.text)
        return r.json

    def test_waiting_books_do_not_count(self):
        self.pile()
        self.assertEqual(self.c.get("/api/books").json, [])
        self.assertEqual(self.c.get("/api/widget").json["items"], [])
        self.assertIn("Sort 1 book from your Nook", self.c.get("/").text)

    def test_read_it(self):
        got = self.sort(self.pile(True), answer="finished", finished="2025", rating=4.5)
        self.assertFalse(got["already"])
        b = self.c.get("/api/books").json[0]
        self.assertEqual((b["status"], b["finished"], b["rating"]), ("finished", "2025", 4.5))
        self.assertIsNotNone(b["cover"])
        self.assertNotIn("from your Nook", self.c.get("/").text)

    def test_other_answers(self):
        self.assertEqual(self.sort(self.pile(title="A"), answer="finished")["book"]["finished"], None)
        self.assertEqual(self.sort(self.pile(title="B"), answer="reading")["book"]["status"], "reading")
        up_next = self.sort(self.pile(title="C"), answer="want")["book"]
        self.assertEqual((up_next["status"], bool(up_next["ready_at"])), ("want", True))
        self.assertIsNone(self.sort(self.pile(title="D"), answer="skip")["book"])
        self.assertEqual(len(self.c.get("/api/books").json), 3)

    def test_bad_answers_leave_it_waiting(self):
        item = self.pile()
        for body in ({}, {"answer": "maybe"}, {"answer": "finished", "finished": "nope"}, {"answer": "finished", "rating": 9}):
            self.sort(item, code=400, **body)
        self.assertEqual(self.c.get("/api/books").json, [])
        self.sort(item, answer="finished")
        self.sort(item, code=400, answer="finished")                 # a double tap adds nothing
        self.assertEqual(len(self.c.get("/api/books").json), 1)
        self.assertEqual(self.c.post("/api/sort/999", json={"answer": "skip"}).status_code, 404)

    def test_undo_and_choose_again(self):
        item = self.pile(True)
        first = self.sort(item, answer="finished")["book"]
        self.c.delete(f"/api/books/{first['id']}/cover")             # the pile still needs the picture
        self.assertEqual(len(self.files()), 1)
        self.assertEqual(self.c.post(f"/api/sort/{item['id']}/undo").json["title"], "The Hobbit")
        self.assertEqual(self.c.get("/api/books").json, [])
        self.assertIsNotNone(self.sort(item, answer="reading")["book"]["cover"])

    def test_undo_never_removes_a_book_that_was_there_before(self):
        item = self.pile()
        mine = self.add(title="The Hobbit", author="J.R.R. Tolkien", review="Mine")
        got = self.sort(item, answer="finished")
        self.assertEqual((got["already"], got["book"]["id"]), (True, mine["id"]))
        self.c.post(f"/api/sort/{item['id']}/undo")
        self.assertEqual(self.c.get("/api/books").json[0]["review"], "Mine")

    def test_loading_twice_adds_nothing(self):
        self.pile()
        self.pile()
        self.assertFalse(self.added)
        self.add(title="Circe")
        self.pile(title="Circe", author="Madeline Miller")
        self.assertFalse(self.added)

    def test_two_volumes_with_one_catalog_entry_stay_two_books(self):
        self.pile(title="Book One", ol_key="OL1W")
        self.pile(title="Book Two", ol_key="OL1W")
        db = books.connect(self.app.config["DB_PATH"])
        self.addCleanup(db.close)
        for item in sorting.waiting(db):
            self.assertFalse(self.sort(item, answer="finished")["already"])
        self.assertEqual(len(self.c.get("/api/books").json), 2)

    def test_page_escapes_titles(self):
        self.pile(title="</script><script>alert(1)</script>")
        r = self.c.get("/sort")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("<script>alert(1)", r.text)


if __name__ == "__main__":
    unittest.main()
