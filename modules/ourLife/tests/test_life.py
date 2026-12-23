"""Run from modules/ourLife: python -m unittest discover -s tests. The hub is faked; no network."""
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app, pages, pictures, views  # noqa: E402

SAM, ALEX = {"id": 1, "name": "Sam", "color": "#2f6f5e"}, {"id": 2, "name": "Alex", "color": "#c2665b"}
PINS = {"1111": SAM, "2222": ALEX}


def jpeg(size=(800, 600), color="teal", taken=None, orientation=None, gps=False, kind="JPEG"):
    img, buf, exif = Image.new("RGB", size, color), io.BytesIO(), Image.Exif()
    if taken:
        exif.get_ifd(0x8769)[0x9003] = taken
    if orientation:
        exif[0x0112] = orientation
    if gps:
        exif.get_ifd(0x8825)[1] = "N"
    img.save(buf, kind, exif=exif)
    return buf.getvalue()


class LifeCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        with mock.patch.dict(os.environ, {"HSH_DATA_DIR": tmp.name, "LIFE_NAME": "", "HSH_PHOTOS_DIR": "", "LIFE_DAY_STARTS": ""}):
            self.app = create_app()
        self.now = datetime(2027, 3, 10, 20, 0)
        self.app.config["NOW"] = lambda: self.now
        self.audit = []
        patch = mock.patch.object(views.requests, "post", side_effect=self.hub)
        patch.start()
        self.addCleanup(patch.stop)
        self.sam, self.alex = self.login("1111"), self.login("2222")

    def hub(self, url, json=None, timeout=None):
        if url.endswith("/audit"):
            self.audit.append(json)
            return mock.Mock(status_code=201)
        person = PINS.get(json["pin"])
        return mock.Mock(status_code=200 if person else 401, json=lambda: {"user": person} if person else {"error": "Incorrect PIN"})

    def login(self, pin, remember=True):
        c = self.app.test_client()
        self.assertEqual(c.post("/api/hello", json={"pin": pin, "remember": remember}).status_code, 200)
        c.who = PINS[pin]["id"]
        return c

    def text(self, c, day, words, version=0, code=200):
        r = c.patch(f"/api/pages/{day}", json={"who": c.who, "text": words, "version": version})
        self.assertEqual(r.status_code, code, r.text)
        return r.json

    def photo(self, c, day, raw=None, code=200):
        r = c.post(f"/api/pages/{day}/photos", data={"who": str(c.who), "photo": (io.BytesIO(raw or jpeg()), "x.jpg")})
        self.assertEqual(r.status_code, code, r.text)
        return r.json

    def files(self):
        return sorted(p for p in (self.dir / "photos").rglob("*") if p.is_file())


class SigningIn(LifeCase):
    def test_everything_needs_a_pin(self):
        c = self.app.test_client()
        for path in ("/", "/write", "/day/2027-03-09", "/year/2027", "/year/2027/story?month=3", "/search?q=a", "/admin", "/year/2027/download", "/year/2027/closing"):
            r = c.get(path)
            self.assertEqual((r.status_code, "/hello" in r.headers.get("Location", "")), (302, True), path)
        self.assertEqual(c.get("/photo/1/page").status_code, 401)
        self.assertEqual(c.patch("/api/pages/2027-03-10", json={}).status_code, 401)
        self.assertEqual(c.put("/api/days/2027-03-09/star", json={"on": True}).status_code, 401)

    def test_every_route_is_guarded(self):
        """A new page can't be added without a sign-in check by accident."""
        open_routes = {"life.hello", "life.sign_in", "life.sign_out"}
        for rule in self.app.url_map.iter_rules():
            if rule.endpoint.startswith("life.") and rule.endpoint not in open_routes:
                self.assertTrue(hasattr(self.app.view_functions[rule.endpoint], "__wrapped__"), rule.endpoint)

    def test_wrong_pin_and_hub_down(self):
        c = self.app.test_client()
        self.assertEqual(c.post("/api/hello", json={"pin": "9999"}).status_code, 401)
        with mock.patch.object(views.requests, "post", side_effect=views.requests.ConnectionError):
            self.assertEqual(c.post("/api/hello", json={"pin": "1111"}).status_code, 503)
        self.assertEqual(c.get("/").status_code, 302)

    def test_a_visit_ends_but_a_remembered_device_does_not(self):
        visit = self.login("1111", remember=False)
        self.assertEqual(visit.get("/").status_code, 200)
        later = views.time.time() + 31 * 60
        with mock.patch.object(views.time, "time", return_value=later):
            self.assertEqual(visit.get("/").status_code, 302)
            self.assertEqual(self.sam.get("/").status_code, 200)
        self.sam.post("/api/bye")
        self.assertEqual(self.sam.get("/").status_code, 302)

    def test_next_stays_inside(self):
        c = self.app.test_client()
        self.assertIn('data-next="/day/2027-03-09"', c.get("/hello?next=/day/2027-03-09").text)
        for bad in ("//evil.example", "https://evil.example", "/\\evil.example", "javascript:alert(1)"):
            self.assertIn('data-next="/"', c.get("/hello", query_string={"next": bad}).text)

    def test_under_the_proxy_prefix(self):
        r = self.app.test_client().get("/write", headers={"X-Forwarded-Prefix": "/life"})
        self.assertEqual(r.headers["Location"], "/life/hello?next=/write")

    def test_someone_else_signed_in_on_the_same_device(self):
        self.sam.post("/api/hello", json={"pin": "2222", "remember": True})
        self.text(self.sam, "2027-03-10", "typed as Sam", code=403)
        self.assertEqual(self.photo(self.sam, "2027-03-10", code=403)["error"][:12], "Someone else")


class Sealing(LifeCase):
    def test_nobody_else_sees_today(self):
        """Every way of looking, while the day is still going."""
        self.text(self.sam, "2027-03-10", "zebra secret")
        pid = self.photo(self.sam, "2027-03-10")["id"]
        self.sam.patch(f"/api/photos/{pid}", json={"who": 1, "caption": "zebra caption"})
        for c in (self.alex, self.sam):
            for path in ("/", "/day/2027-03-10", "/year/2027", "/year/2027/story?month=3", "/year/2027/story?starred", "/search?q=zebra", "/admin", "/admin?day=2027-03-10"):
                page = c.get(path)
                self.assertEqual(page.status_code, 200, path)
                self.assertNotIn("secret", page.text, path)
                self.assertNotIn("zebra caption", page.text, path)
                self.assertNotIn("/photo/", page.text, path)
        for size in ("page", "tile", "original"):
            self.assertEqual(self.alex.get(f"/photo/{pid}/{size}").status_code, 404)
            self.assertEqual(self.sam.get(f"/photo/{pid}/{size}").status_code, 200)
        z = zipfile.ZipFile(io.BytesIO(self.alex.get("/year/2027/download").data))
        self.assertEqual(z.namelist(), ["2027/2027.json"])
        self.assertEqual(json.loads(z.read("2027/2027.json"))["days"], [])
        self.assertEqual(self.alex.put("/api/cover", json={"photo": pid}).status_code, 404)
        self.assertEqual(self.alex.put("/api/days/2027-03-10/star", json={"on": True}).status_code, 400)

    def test_nothing_hints_that_the_other_has_written(self):
        """Alex's screens are byte for byte the same before and after Sam writes."""
        paths = ("/", "/write", "/day/2027-03-10", "/year/2027", "/api/widget", "/api/alerts", "/admin")
        before = {p: self.alex.get(p).data for p in paths}
        self.text(self.sam, "2027-03-10", "zebra")
        self.photo(self.sam, "2027-03-10")
        self.assertEqual({p: self.alex.get(p).data for p in paths}, before)
        self.assertIn("Add to today", self.sam.get("/").text)

    def test_writing_never_shows_the_other_page_even_for_open_days(self):
        self.text(self.sam, "2027-03-01", "zebra")
        page = self.alex.get("/write?day=2027-03-01").text
        self.assertNotIn("zebra", page)
        self.assertNotIn("Sam", page)

    def test_opens_at_five_in_the_morning(self):
        self.text(self.sam, "2027-03-10", "zebra")
        for when, visible in ((datetime(2027, 3, 11, 0, 30), False), (datetime(2027, 3, 11, 4, 59, 59), False), (datetime(2027, 3, 11, 5, 0), True)):
            self.now = when
            self.assertEqual("zebra" in self.alex.get("/day/2027-03-10").text, visible, when)
        self.assertIn("Yesterday is ready to open", self.alex.get("/").text)

    def test_after_midnight_still_belongs_to_the_evening(self):
        self.now = datetime(2027, 3, 11, 1, 15)
        self.assertIn("Wednesday, March 10, 2027", self.sam.get("/write").text)
        self.text(self.sam, "2027-03-11", "too soon", code=400)

    def test_a_missed_day_opens_at_once(self):
        self.text(self.sam, "2027-03-02", "late")
        self.assertIn("late", self.alex.get("/day/2027-03-02").text)
        self.assertIn("written Wednesday, March 10, 2027", self.alex.get("/day/2027-03-02").text)

    def test_closing_notes_wait_for_new_year(self):
        put = lambda c, words: c.put("/api/years/2027/closing", json={"who": c.who, "text": words})
        self.assertEqual(put(self.sam, "x").status_code, 400)                   # not in March
        self.now = datetime(2027, 12, 20, 12)
        self.assertEqual(put(self.sam, "what a zebra").status_code, 200)
        for path in ("/year/2027", "/year/2027/closing"):
            self.assertNotIn("zebra", self.alex.get(path).text)
        self.assertIn("zebra", self.sam.get("/year/2027/closing").text)
        self.now = datetime(2028, 1, 1, 9)
        self.assertIn("zebra", self.alex.get("/year/2027").text)


class Locking(LifeCase):
    def test_a_week_from_the_first_save(self):
        v = self.text(self.sam, "2027-03-10", "one")["page"]["version"]
        self.now += timedelta(days=3)
        v = self.text(self.sam, "2027-03-10", "two", v)["page"]["version"]       # editing doesn't extend it
        self.now = datetime(2027, 3, 17, 19, 59)
        v = self.text(self.sam, "2027-03-10", "three", v)["page"]["version"]
        self.now = datetime(2027, 3, 17, 20, 0)
        self.text(self.sam, "2027-03-10", "four", v, code=423)

    def test_everything_about_the_page_locks(self):
        self.text(self.sam, "2027-03-10", "one")
        pid = self.photo(self.sam, "2027-03-10")["id"]
        self.now += timedelta(days=8)
        self.photo(self.sam, "2027-03-10", code=423)
        for body in ({"caption": "x"}, {"shown": False}):
            self.assertEqual(self.sam.patch(f"/api/photos/{pid}", json={"who": 1, **body}).status_code, 423)
        self.assertEqual(self.sam.patch("/api/pages/2027-03-10", json={"who": 1, "shuffle": True}).status_code, 423)
        self.assertEqual(self.sam.post("/api/photos/move", json={"who": 1, "ids": [pid], "day": "2027-03-12"}).status_code, 423)
        self.assertEqual(len(self.files()), 3)                                   # the refused photo left nothing behind
        self.assertIn("This page is locked", self.sam.get("/write?day=2027-03-10").text)

    def test_an_old_day_written_today_gets_its_full_week(self):
        v = self.text(self.sam, "2026-12-25", "Christmas")["page"]["version"]
        self.now += timedelta(days=6)
        self.text(self.sam, "2026-12-25", "Christmas!", v)

    def test_a_locked_page_leaves_the_other_persons_open(self):
        self.text(self.sam, "2027-03-01", "mine")
        self.now += timedelta(days=30)
        self.text(self.alex, "2027-03-01", "finally")

    def test_reopening(self):
        v = self.text(self.sam, "2027-03-10", "tpyo")["page"]["version"]
        self.now += timedelta(days=30)
        page_id = pages.connect(self.app.config["DB_PATH"]).execute("SELECT id FROM pages").fetchone()[0]
        ask = lambda pin: self.alex.post("/api/reopen", json={"page": page_id, "pin": pin})
        self.assertEqual(ask("9999").status_code, 401)
        self.text(self.sam, "2027-03-10", "typo", v, code=423)
        self.assertEqual(ask("2222").status_code, 200)
        self.assertEqual((self.audit[0]["user"], self.audit[0]["detail"]), ("Alex", "Sam's page for 2027-03-10, for one hour"))
        self.assertEqual(ask("2222").status_code, 400)                           # already open
        v = self.text(self.sam, "2027-03-10", "typo", v)["page"]["version"]
        self.now += timedelta(minutes=61)
        self.text(self.sam, "2027-03-10", "more", v, code=423)

    def test_only_locked_pages_are_listed(self):
        self.text(self.sam, "2027-03-01", "new page about an old day")
        self.assertIn("Nothing is locked yet", self.sam.get("/admin").text)
        self.now += timedelta(days=7)
        self.assertIn("Monday, March 1, 2027", self.sam.get("/admin").text)


class Writing(LifeCase):
    def test_days(self):
        for bad in ("2027-03-11", "2027-02-30", "1492-10-12", "today", "2027-3-1"):
            self.text(self.sam, bad, "x", code=400)

    def test_two_devices(self):
        self.text(self.sam, "2027-03-10", "phone")
        self.text(self.sam, "2027-03-10", "stale tablet", 0, code=409)
        self.assertEqual(self.text(self.sam, "2027-03-10", "phone", 0)["page"]["text"], "phone")    # same words: nothing to fight over

    def test_limits(self):
        self.text(self.sam, "2027-03-10", "x" * 20_001, code=400)
        self.assertEqual(self.sam.patch("/api/pages/2027-03-10", json={"who": 1, "text": ["x"]}).status_code, 400)
        with mock.patch.object(pages, "MAX_PHOTOS", 1):
            self.photo(self.sam, "2027-03-10")
            self.photo(self.sam, "2027-03-10", code=400)

    def test_emptied_page_disappears(self):
        self.text(self.sam, "2027-03-01", "oops")
        self.assertIsNone(self.text(self.sam, "2027-03-01", "", 1)["page"]["saved_at"])
        self.assertIn("Nobody wrote about this day", self.alex.get("/day/2027-03-01").text)

    def test_words_are_never_html(self):
        bad = "</textarea><script>alert(1)</script>"
        self.text(self.sam, "2027-03-01", bad)
        pid = self.photo(self.sam, "2027-03-01")["id"]
        self.sam.patch(f"/api/photos/{pid}", json={"who": 1, "caption": '"><script>alert(1)</script>'})
        for path in ("/write?day=2027-03-01", "/day/2027-03-01", "/year/2027/story?month=3", "/search?q=alert", "/search?q=<script>alert(1)"):
            self.assertNotIn("<script>alert(1)", self.sam.get(path).text, path)

    def test_only_your_own_photos(self):
        pid = self.photo(self.sam, "2027-03-01")["id"]
        for body in ({"caption": "mine now"}, {"shown": False}):
            self.assertEqual(self.alex.patch(f"/api/photos/{pid}", json={"who": 2, **body}).status_code, 404)
        self.assertEqual(self.alex.post("/api/photos/move", json={"who": 2, "ids": [pid], "day": "2027-03-02"}).status_code, 404)

    def test_take_off_put_back_and_purge(self):
        pid = self.photo(self.sam, "2027-03-10")["id"]
        self.sam.patch(f"/api/photos/{pid}", json={"who": 1, "shown": False})
        self.assertEqual(self.sam.get(f"/photo/{pid}/page").status_code, 404)
        self.assertEqual(self.sam.patch(f"/api/photos/{pid}", json={"who": 1, "shown": True}).json["page"]["photos"], 1)
        self.sam.patch(f"/api/photos/{pid}", json={"who": 1, "shown": False})
        self.now += timedelta(days=29)
        self.photo(self.sam, "2027-04-01")
        self.assertEqual(len(self.files()), 6)
        self.now += timedelta(days=2)
        self.photo(self.sam, "2027-04-02")
        self.assertEqual(len(self.files()), 6)                                   # the removed one is gone, the new one is here

    def test_photos_from_another_day(self):
        got = self.photo(self.sam, "2027-03-10", jpeg(taken="2027:03:07 01:30:00"))
        self.assertEqual((got["taken"], got["taken_text"]), ("2027-03-06", "Saturday, March 6, 2027"))      # 1:30 AM is still Saturday's night
        self.assertEqual(self.sam.post("/api/photos/move", json={"who": 1, "ids": [got["id"]], "day": got["taken"]}).status_code, 200)
        self.assertIn("/photo/", self.alex.get("/day/2027-03-06").text)
        self.assertNotIn("/photo/", self.sam.get("/write").text)
        self.assertIsNone(self.photo(self.sam, "2027-03-10", jpeg(taken="2031:01:01 10:00:00"))["taken"])   # a camera with a wrong clock


class Photos(LifeCase):
    def test_original_is_untouched_and_copies_are_clean(self):
        raw = jpeg((3000, 2000), taken="2027:03:10 10:00:00", gps=True)
        pid = self.photo(self.sam, "2027-03-10", raw)["id"]
        self.assertEqual(self.sam.get(f"/photo/{pid}/original").data, raw)
        for size, box in (("page", (1600, 1067)), ("tile", (240, 240))):
            img = Image.open(io.BytesIO(self.sam.get(f"/photo/{pid}/{size}").data))
            self.assertEqual((img.size, len(img.getexif())), (box, 0))

    def test_sideways_phone_photo(self):
        pid = self.photo(self.sam, "2027-03-10", jpeg((800, 600), orientation=6))["id"]
        self.assertEqual(Image.open(io.BytesIO(self.sam.get(f"/photo/{pid}/page").data)).size, (600, 800))
        self.assertEqual(tuple(pages.connect(self.app.config["DB_PATH"]).execute("SELECT w, h FROM photos").fetchone()), (600, 800))

    def test_iphone_and_other_kinds(self):
        for kind in ("HEIF", "PNG", "WEBP"):
            pid = self.photo(self.sam, "2027-03-10", jpeg(kind=kind))["id"]
            self.assertEqual(self.sam.get(f"/photo/{pid}/page").mimetype, "image/jpeg")
            self.assertIn("attachment", self.sam.get(f"/photo/{pid}/original").headers["Content-Disposition"])

    def test_phone_jpeg_with_extra_frames(self):
        buf = io.BytesIO()
        Image.new("RGB", (800, 600), "red").save(buf, "MPO", save_all=True, append_images=[Image.new("RGB", (80, 60))])
        pid = self.photo(self.sam, "2027-03-10", buf.getvalue())["id"]
        self.assertEqual(self.sam.get(f"/photo/{pid}/original").mimetype, "image/jpeg")

    def test_not_photos(self):
        for raw in (b"hello", b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>", jpeg((2000, 2000))[:3000], b"GIF89a" + b"\0" * 50):
            self.photo(self.sam, "2027-03-10", raw, code=400)
        with mock.patch.object(pictures, "MAX_PIXELS_JPEG", 1000):
            self.photo(self.sam, "2027-03-10", code=400)
        self.assertEqual(self.files(), [])
        self.assertIsNone(self.sam.get("/api/widget").json["items"] or None)

    def test_full_disk(self):
        with mock.patch.object(pictures, "free_space", return_value=(10 ** 9, 10 ** 12)):
            self.assertIn("nearly full", self.photo(self.sam, "2027-03-10", code=400)["error"])
            self.assertEqual(self.sam.get("/api/alerts").json[0]["level"], "crit")
        with mock.patch.object(pictures, "free_space", return_value=(5 * 1024 ** 3, 10 ** 12)):
            self.assertEqual(self.sam.get("/api/alerts").json[0]["level"], "warn")
        self.assertEqual(self.sam.get("/api/alerts").json, [])

    def test_storage_report(self):
        self.photo(self.sam, "2027-03-10")
        s = self.sam.get("/api/admin").json["storage"]
        self.assertEqual((s["used"], s["note"]), (sum(p.stat().st_size for p in self.files()), "1 photo"))
        self.now += timedelta(days=30)
        with mock.patch.object(pictures, "free_space", return_value=(pictures.STOP_BELOW + s["used"] * 100, 10 ** 12)):
            self.assertIn("Room for about 8 years", self.sam.get("/api/admin").json["storage"]["note"])


class Yearbook(LifeCase):
    def fill(self):
        self.text(self.sam, "2026-03-10", "A year ago, by the sea")
        self.text(self.sam, "2027-02-03", "Snow day with 100% cocoa")
        self.text(self.alex, "2027-02-03", "Alex on the snow")
        self.pic = self.photo(self.alex, "2027-02-14")["id"]
        self.alex.patch(f"/api/photos/{self.pic}", json={"who": 2, "caption": "Dinner by candle"})

    def test_year_page(self):
        self.fill()
        page = self.sam.get("/year/2027").text
        self.assertIn("<strong>2 days</strong>, 1 photo so far", page)
        self.assertIn('aria-label="Wednesday, February 3: Sam and Alex"', page)
        self.assertNotIn("April", page)                                          # months that haven't happened
        self.assertEqual(self.sam.get("/year/2028").status_code, 404)
        self.assertIn("December", self.sam.get("/year/2026").text)

    def test_calendar_starts_on_the_right_weekday(self):
        page = self.sam.get("/year/2026").text
        march = page.split(">March<")[1].split("</section>")[0]                  # March 1, 2026 is a Sunday
        self.assertEqual(march.split('class="cell')[0].count("<span></span>"), 0)
        january = page.split(">January<")[1].split("</section>")[0]              # January 1, 2026 is a Thursday
        self.assertEqual(january.split('class="cell')[0].count("<span></span>"), 4)

    def test_stars_and_highlights(self):
        self.fill()
        self.assertNotIn("Read the highlights", self.sam.get("/year/2027").text)
        self.sam.put("/api/days/2027-02-03/star", json={"on": True})
        self.assertIn("Read the highlights", self.alex.get("/year/2027").text)
        story = self.alex.get("/year/2027/story?starred").text
        self.assertIn("Snow day", story)
        self.assertNotIn("Dinner", story)
        self.assertNotIn("Snow day", self.alex.get("/year/2027/story?starred&who=2").text)
        self.sam.put("/api/days/2027-02-03/star", json={"on": False})
        self.assertIn("Nothing here yet", self.alex.get("/year/2027/story?starred").text)

    def test_cover(self):
        self.fill()
        other = self.photo(self.sam, "2027-03-01")["id"]
        cover = lambda: pages.cover_of(pages.connect(self.app.config["DB_PATH"]), date(2027, 3, 10), 2027)
        self.assertEqual(cover(), self.pic)
        self.sam.put("/api/days/2027-03-01/star", json={"on": True})
        self.assertEqual(cover(), other)                                         # starred days come first
        self.assertEqual(self.sam.put("/api/cover", json={"photo": self.pic}).json["year"], 2027)
        self.assertEqual(cover(), self.pic)                                      # a choice beats both

    def test_on_this_day(self):
        self.fill()
        self.assertIn("A year ago, by the sea", self.alex.get("/").text)
        widget = self.sam.get("/api/widget")
        self.assertIn("On this day in 2026", widget.text)
        self.assertNotIn("sea", widget.text)                                     # the dashboard never shows words

    def test_search(self):
        self.fill()
        days = lambda q: [h["day"] for h in pages.search(pages.connect(self.app.config["DB_PATH"]), date(2027, 3, 10), **q)]
        self.assertEqual(days({"words": "snow"}), ["2027-02-03", "2027-02-03"])
        self.assertEqual(days({"words": "snow", "person": 2}), ["2027-02-03"])
        self.assertEqual(days({"words": "by"}), ["2027-02-14", "2026-03-10"])     # captions too
        self.assertEqual(days({"words": "by", "year": 2026}), ["2026-03-10"])
        self.assertEqual(days({"words": "snow cocoa"}), ["2027-02-03"])
        self.assertEqual((days({"words": "100%"}), days({"words": "1%0"}), days({"words": "_"}), days({"words": " "})), (["2027-02-03"], [], [], []))
        self.assertIn("<mark>Snow</mark>", self.sam.get("/search?q=snow").text)

    def test_download(self):
        self.fill()
        r = self.sam.get("/year/2027/download")
        z = zipfile.ZipFile(io.BytesIO(r.data))
        self.assertIsNone(z.testzip())
        self.assertEqual(sorted(z.namelist()), ["2027/2027-02-03/Alex.txt", "2027/2027-02-03/Sam.txt", "2027/2027-02-14/Alex-1.jpg", "2027/2027-02-14/Alex.txt", "2027/2027.json"])
        self.assertEqual(z.read("2027/2027-02-14/Alex-1.jpg"), jpeg())
        book = json.loads(z.read("2027/2027.json"))
        self.assertEqual(book["days"][1]["pages"][0]["photos"][0], {"file": "2027-02-14/Alex-1.jpg", "caption": "Dinner by candle", "taken": None})

    def test_neighbours(self):
        self.fill()
        page = self.sam.get("/day/2027-02-03").text
        self.assertIn("/day/2026-03-10", page)
        self.assertIn("/day/2027-02-14", page)


class Arranging(unittest.TestCase):
    def test_every_photo_once_in_order(self):
        for count in range(0, 13):
            photos = [{"id": i, "w": 300 + 170 * (i % 5), "h": 400} for i in range(count)]
            for seed in range(40):
                rows = pages.arrange(photos, seed)
                self.assertEqual([p["id"] for r in rows for p in r["photos"]], list(range(count)))
                self.assertTrue(all(20 <= r["width"] <= 100 for r in rows))
                self.assertEqual(rows, pages.arrange(photos, seed))

    def test_shuffling_changes_it(self):
        photos = [{"id": i, "w": 400, "h": 300} for i in range(5)]
        self.assertGreater(len({json.dumps(pages.arrange(photos, s)) for s in range(10)}), 8)


class Contract(LifeCase):
    def test_endpoints(self):
        c = self.app.test_client()
        self.assertEqual(c.get("/api/health").json["status"], "ok")
        m = c.get("/api/manifest").json
        self.assertEqual((m["id"], m["name"], m["has_widget"]), ("life", "Our Life", True))
        self.assertEqual(c.get("/api/widget").json, {"type": "list", "items": [], "empty": "Write the first page"})
        self.assertEqual(c.get("/api/admin").json["links"][0]["path"], "admin")

    def test_pages_are_not_cached(self):
        self.assertEqual(self.sam.get("/day/2027-03-09").headers["Cache-Control"], "no-store")

    def test_restart_keeps_everyone_signed_in(self):
        key = self.app.config["SECRET_KEY"]
        with mock.patch.dict(os.environ, {"HSH_DATA_DIR": str(self.dir)}):
            self.assertEqual(create_app().config["SECRET_KEY"], key)


if __name__ == "__main__":
    unittest.main()
