# readingNook ("The Reading Nook")

A bookshelf for one avid reader: every book read, the one being read now, and the pile that's up next, with dates, stars and reviews. How it works: [ARCHITECTURE.md](ARCHITECTURE.md).

## Run

The root `compose.yaml` starts this module with everything else. To start or update just this one, from the repo root:

```powershell
copy modules\readingNook\.env.example modules\readingNook\.env      # then set NOOK_NAME, TZ and (optional) DISCORD_WEBHOOK_URL
docker compose up -d --build nook
```

Open <http://localhost/nook/>. The hub entry (`hub/config/modules.yaml`) and route (`proxy/routes/nook.caddy`) are already in place. If the hub was running before you got this module, update everything once (for the new `book` icon) and reload the proxy:

```powershell
docker compose up -d --build
docker compose exec proxy caddy reload --config /etc/caddy/Caddyfile
```

## Using it

| On the page | What it does |
|---|---|
| **The dashed space** on the first shelf | Look up a book by title or author, tap its cover, then tap where it goes: *Reading it now*, *Just finished*, *Read it before*, *Up next* or *Ask for it*. Stays open so you can add several. Not in the catalog? Add it yourself. |
| **Any book** | Flies off the shelf and opens. Everything on the card saves by itself. |
| **Started / Finished stamps** | Tap an empty one to stamp today. Tap a stamped one to change it to another day, just a year, or "can't remember". |
| **Stars** | Tap the left half of a star for a half. Tap the same spot again to clear. |
| **Change cover** | Pick from every edition's cover, choose or drop a picture, or paste one. |
| **"Books read by date read, newest first, as spines"** | Tap an underlined word to change it. Sorts: date read, title, author, date published, stars, length, color. |
| **The e-reader** | The book being read now, and which day of it this is |
| **The lamp** | Day or evening light, remembered on each device |
| **Sort books from your Nook** | Shown while books from an e-reader are waiting. One cover at a time: *Read it*, *Reading it*, *Up next* or *Not mine*. |
| **Find your next read** | Six recommendation sites, plus maps of authors similar to the favorites on the shelf |

## Book requests (Discord)

**Ask for it** posts the title, author and cover to a Discord channel. Once the book is loaded, open it from the link in the message and tap **It's on the Nook**; it then shows as *Ready* in the pile. Open requests also appear on the hub dashboard.

1. In Discord, open the channel's settings → **Integrations** → **Webhooks** → **New Webhook** → **Copy Webhook URL**.
2. Paste it into `.env` as `DISCORD_WEBHOOK_URL=`. Treat it like a password.
3. Run `docker compose up -d nook` from the repo root to pick it up.
4. For a buzz on your phone, set that channel's notifications to **All Messages**.

The link in the message uses the address the request came from, so it opens on your phone when the tablet uses the server's LAN address (not `localhost`) and the phone is on the home network.

## Bringing in books from an e-reader

`tools/load_sort_pile.py` puts a list of books on the sort pile, with covers. They don't count as read, and don't appear on the shelf, until they're sorted at `/nook/sort`.

1. Save the list as `data/nook-import/sort-list.json` (git-ignored). Only `title` and `author` are required:

   ```json
   [{"title": "Circe", "author": "Madeline Miller", "loaded": "2024-01-10", "opened": "2024-02-03"}]
   ```

   `loaded` is the day the file was copied to the e-reader. `opened` is the day it was last opened there; it is offered as the finish date. The top of the script lists the other fields.
2. Load it, from the repo root. Always run it inside the container: SQLite can't safely share an open database between Windows and Docker.

   ```powershell
   docker compose exec nook python tools/load_sort_pile.py /data/nook-import/sort-list.json /data
   ```

Books already in the pile or in the nook are skipped, so it's safe to run again.

## Configuration (`.env`)

| Variable | Default | |
|---|---|---|
| `NOOK_NAME` | `The Reading Nook` | Name on the page and the dashboard tile |
| `TZ` | `Etc/UTC` | Your timezone |
| `DISCORD_WEBHOOK_URL` | empty (requests off) | Where requests go. Secret. |
| `KIT_URL` | `/kit` | Where the browser loads the shared UI kit |

## AI tools

One file per tool in `app/tools/`. AI Access exposes them as `nook__<tool>`.

| Tool | Tier | |
|---|---|---|
| `list_books` | read | The collection with dates, stars and reviews |
| `add_book` | write | Adds a book and looks up its author, year, pages and cover |
| `update_book` | write | Status, dates, stars, review |

An AI device with read access can read the reviews.

## Backup

Everything is in `data/` (git-ignored): `nook.db` and `covers/`, plus `nook-import/` if books were loaded from an e-reader. From the repo root, stop the module with `docker compose stop nook`, copy the whole folder, then `docker compose start nook`. Nothing backs it up automatically yet.

## Tests

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m unittest discover -s tests -v   # 45 tests; Open Library and Discord are faked
```

## Local run without Docker (optional)

```powershell
$env:HSH_DATA_DIR="C:\temp\nook-demo"; $env:HSH_DEV_KIT_DIR="..\..\hub\kit"
.venv\Scripts\python wsgi.py    # http://localhost:5005
```
