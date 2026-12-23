# ourLife — Architecture (v0.1)

System context: [`docs/FDS.html`](../../docs/FDS.html) §8.8. Module contract: [root README](../../README.md#module-contract).

## Container

| Service | Internal URL | Public path |
|---|---|---|
| `life` | `http://life:5000` | `/life/` (via Caddy, prefix stripped) |

Flask + gunicorn (2 workers × 4 threads). Makes no outgoing internet requests.

## Decisions

| Topic | Decision |
|---|---|
| Privacy | A shared scrapbook, not an encrypted vault. The app keeps today's pages sealed, but whoever runs the server can open the files in `data/`. |
| Sign-in | The household PIN, checked by the hub. A device can be remembered (400 days); otherwise a visit ends after 30 idle minutes. |
| Writing and reading | Always separate screens, so nobody's page is colored by the other's |
| Sealing | By day, not by who has written: a page opens at the next day start even if the other person wrote nothing |
| Yearbook | Digital and searchable. The zip download covers "readable without this app". |
| Photos | The original is kept byte for byte. Browsers get smaller copies without camera or location data. |
| AI tools | None. No page or photo is available through AI Access. |
| Look | An old photo album. Handwriting comes from the device's own fonts, so it looks a little different on each. |

## Code map

| File | Responsibility |
|---|---|
| `app/__init__.py` | `MANIFEST`, app factory, migrations, module contract, `/api/admin` |
| `app/pages.py` | The rules: days, sealing, locking, search, Yearbooks, storage totals. Every read of someone else's page goes through here. |
| `app/pictures.py` | Checks photos, stores originals and copies, watches free space |
| `app/export.py` | The year as a zip, streamed so it's never built in memory or on disk |
| `app/views.py` | Pages, JSON API, sign-in |
| `app/static/life.js` | Sign-in, envelope, stars, filters, photo viewer |
| `app/static/write.js` | The writing page: autosave, uploads, drafts, conflicts, sealing |

## Rules

- **A day** runs from `LIFE_DAY_STARTS` (5 AM) to 5 AM, so a page written after midnight belongs to the evening before.
- **Visible** means the day is before today, or the page is your own. Photos follow their page. A sealed photo answers 404, the same as one that doesn't exist.
- **Locked** 7 days after the first save (`saved_at`), unless `reopened_until` is in the future. Only the writer can edit, even then.
- **Two devices:** each text save carries the page's `version`. A stale one gets 409, and the page offers **Keep both versions**.
- **Drafts:** unsaved words stay in the browser's storage until the server has them, so losing Wi-Fi doesn't lose them. Photos need the connection.
- **Removed photos** can be put back from the undo message. The files are erased after 30 days.
- **Closing notes** can be written from December and open when the year ends.
- **Dashboard tile:** never shows words, photos or who has written.

## API

Everything except the contract endpoints, `/hello`, `/api/hello` and `/api/bye` needs a sign-in.

| Route | |
|---|---|
| `GET /`, `/write?day=`, `/day/<day>`, `/search` | Home; write; read a day; search |
| `GET /year/<y>`, `/year/<y>/story`, `/year/<y>/closing`, `/year/<y>/download` | Yearbook; read through; closing note; zip |
| `GET /admin`, `POST /api/reopen` | Locked pages; reopen one (asks for a PIN, audited) |
| `POST /api/hello`, `POST /api/bye` | Sign in, sign out |
| `PATCH /api/pages/<day>`, `POST …/photos` | Save words or shuffle; add one photo (80 MB at most) |
| `PATCH /api/photos/<id>`, `POST /api/photos/move` | Caption, remove, put back; move to another day |
| `GET /photo/<id>/<page, tile or original>` | A photo |
| `PUT /api/days/<day>/star`, `PUT /api/cover`, `PUT /api/years/<y>/closing` | Star; Yearbook cover; closing note |
| `GET /api/admin` | Storage and links for the hub's Admin page. Blocked from the LAN by Caddy. |

Alerts: one `warn` when less than 10 GB is free, `crit` when photos are being refused.

## Data

`data/life.db` (WAL): `people`, `pages`, `photos`, `stars`, `yearbooks`, `closing_notes` and `schema_migrations`; the columns are described in `migrations/001_init.sql`. `data/secret_key` signs the sign-in cookies; deleting it signs everyone out.

Photos are in `YYYY-MM/` folders by upload month: `<token>.<ext>` (original), `<token>.page.jpg` (1600 px at most) and `<token>.tile.jpg` (240 px). JPEG, PNG, WebP and HEIC are accepted.

People are copied from the hub at sign-in, so old pages keep their names if a member is later removed there.

## Limits

- The hub has no HTTPS, so pages and photos cross the home network unencrypted, like the rest of HSH.
- An original photo includes its camera data, and often its location. **Save original** and the zip contain it.
- No video, and no import of older photos in bulk yet.
- If a hub member is deleted and added again, they count as a new person here and can't edit their old pages.
