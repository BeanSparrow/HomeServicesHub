# ourLife ("Our Life")

A shared scrapbook. Each person adds a page a day, with photos and a few words. Pages stay sealed until the next morning, and over a year they build up a Yearbook to browse, search and look back on. How it works: [ARCHITECTURE.md](ARCHITECTURE.md).

## Run

The root `compose.yaml` starts this module with everything else. To start or update just this one, from the repo root:

```powershell
copy modules\ourLife\.env.example modules\ourLife\.env      # then set TZ, which decides when a day ends
docker compose up -d --build life
```

Set up the household members and their PINs in the hub's **Admin** first.

Open <http://localhost/life/>. The hub entry (`hub/config/modules.yaml`) and route (`proxy/routes/life.caddy`) are already in place. If the hub was running before you got this module, update everything once (for the new `album` icon and the Storage section in Admin) and reload the proxy:

```powershell
docker compose up -d --build
docker compose exec proxy caddy reload --config /etc/caddy/Caddyfile
```

On a phone, open the server's LAN address on the home Wi-Fi and tick **Remember me on this device**.

## Using it

| On the page | What it does |
|---|---|
| **Write today's page** | Photos, captions and words. Everything saves by itself. **Shuffle** rearranges the photos. |
| **Different day** | Write about a day you missed. If a photo was taken on another day, the page offers to move it there. |
| **The envelope** | Yesterday, ready to open. Both pages appear side by side. |
| **The star** on a day | Makes it one of the year's highlights |
| **A Yearbook** | The whole year at a glance. Tap a day to open it, a month to read through it, or show only starred days or one person's. |
| **Read the highlights** | The starred days, one after another |
| **Any photo** | Opens large. **Use as the cover** puts it on that year's Yearbook. **Save original** downloads the untouched file. |
| **Your closing note** | A few words on the whole year, from December on. Both notes open on January 1. |
| **Search** | Words and captions, across every year |
| **Save a copy** | Downloads the year as a zip of ordinary folders: photos, a text file per page, and everything as JSON |

## When pages open and lock

- **Sealed:** only the writer can see today's page. It opens for both people at 5 AM. Nothing on screen hints that the other person has written.
- **A page for a past day** opens straight away.
- **Locked:** a page can be changed for a week after it was first saved.
- **To fix something later:** hub **Admin** → **Storage** → **Reopen a locked page**. Any household PIN reopens it for an hour, for its writer to edit. It's recorded in the activity log.

## Storage

Hub **Admin** → **Storage** shows the space used and free, and roughly how long the rest will last. The dashboard warns when less than 10 GB is free. Below 2 GB, new photos are refused; words still save.

Photos are kept in `data/photos`. To use another drive:

1. From the repo root: `docker compose stop life`
2. Copy everything in `data/photos` to the new folder.
3. Set `LIFE_PHOTOS` in `.env` to that folder, then run `docker compose up -d life` from the repo root.

## Configuration (`.env`)

| Variable | Default | |
|---|---|---|
| `LIFE_NAME` | `Our Life` | Name on the page, the Yearbooks and the dashboard tile |
| `TZ` | `Etc/UTC` | Your timezone. It decides when a day ends. |
| `LIFE_DAY_STARTS` | `5` | The hour a new day starts (0 to 12) |
| `LIFE_PHOTOS` | `./data/photos` | Where photos are kept |

## Backup

**Nothing backs this up automatically yet, and these photos may not exist anywhere else.** Until that's set up, run `docker compose stop life` from the repo root, copy `data/` (and the `LIFE_PHOTOS` folder, if you moved it) to another drive, then `docker compose start life`. Everything is in there: `life.db`, `secret_key` and the photos. **Save a copy** on each Yearbook is a readable extra, not a full backup.

## Tests

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m unittest discover -s tests -v   # 48 tests; the hub is faked
```

## Local run without Docker (optional)

Signing in needs a hub that answers at `HUB_URL`.

```powershell
$env:HSH_DATA_DIR="C:\temp\life-demo"; $env:HSH_DEV_KIT_DIR="..\..\hub\kit"; $env:HUB_URL="http://localhost:5000"
.venv\Scripts\python wsgi.py    # http://localhost:5006
```
