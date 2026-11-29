# moduleTemplate — Architecture

## Container

| Service | Internal URL | Public path |
|---|---|---|
| `moduletemplate` | `http://moduletemplate:5000` | `/template/` (via Caddy, prefix stripped) |

Flask + gunicorn (2 workers × 4 threads). The module joins the external network `hsh_net`. It keeps no in-memory state, so it can run multiple workers safely.

## Code map

| File | Responsibility |
|---|---|
| `app/__init__.py` | `MANIFEST`, app factory, migrations, hub helpers, contract endpoints, demo routes |
| `app/templates/base.html` | Standard module page: kit CSS/JS, header with back-to-hub button, title, clock |
| `app/templates/index.html` | Demo UI (tap counter) |
| `migrations/NNN_*.sql` | Schema, applied in order at startup |
| `app/tools/__init__.py` | Shared AI-tool registry (identical in every module): discovers tool files, validates arguments, serves the internal-only `/api/tools` endpoints |
| `app/tools/<tool>.py` | One AI tool per file: `TOOL` metadata + `run(args, ctx)` |

## Patterns to keep in every module

- **ProxyFix(x_prefix=1)** so `url_for()` produces `/template/...` behind Caddy. Pass URLs to JS through `data-url` attributes and never hard-code them.
- **Protected action:** the browser calls `HSH.protectedAction({url})` and the module POST receives `{pin}`. The module then:
  1. calls `hub_verify_pin()`
  2. on success, does the work
  3. calls `hub_audit()`

  The module never stores PINs.
- **Contract endpoints must be fast (well under 2 s).** Compute widget data from the local DB, not from slow external calls.
- **Data stays in `/data/<id>.db`.** Nothing is shared with other modules.

## Data

`data/template.db`: `taps(id, ts, user)` and `schema_migrations`.
