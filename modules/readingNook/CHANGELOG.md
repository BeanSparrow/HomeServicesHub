# Changelog — readingNook

All notable changes to this service. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions: [SemVer](https://semver.org/).

## [Unreleased]
### Changed
- 2026-12-23: Keeps its own scene when the device has a wallpaper (`<html data-scene="own">`).
- 2026-12-23: Follows the Auto / Light / Dark choice made on the dashboard (loads the kit's `theme.js`). The lamp still wins once it has been used.
- 2026-12-23: Started by the root `compose.yaml`, which includes this module's. Its Compose project is now `hsh-hub`; settings and data stay in this folder. Containers from the old project must be removed once (see the root README, *Moving from separate stacks*).

### Added
- 2026-12-23: **Sort your books** (version 0.2.0). Books found on an e-reader wait on a pile (`002_sort_pile.sql`) and are sorted one cover at a time at `/sort`, with stars and a finish date. `tools/load_sort_pile.py` loads the pile. 45 tests.
- 2026-12-23: **The Reading Nook**, first version.
  - Bookshelf of spines or covers, arranged by date read, title, author, date published, stars, length or color.
  - Open-book view with date stamps, half-star ratings and an autosaving review.
  - Book lookup and covers from Open Library; own pictures by upload, drop or paste; drawn covers for the rest.
  - Reading now on an e-reader, an up-next pile, and a lamp for day or evening light.
  - **Find your next read:** six recommendation sites and similar-author maps.
  - **Ask for it:** book requests to Discord, with a Ready mark once the book is loaded.
  - Dashboard widget, open-request alerts, and AI tools `list_books`, `add_book`, `update_book`.
  - 36 tests.
