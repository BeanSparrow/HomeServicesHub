# Changelog — ourLife

All notable changes to this service. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions: [SemVer](https://semver.org/).

## [Unreleased]
### Changed
- 2026-12-23: Keeps its own scene when the device has a wallpaper (`<html data-scene="own">`).
- 2026-12-23: Follows the Auto / Light / Dark choice made on the dashboard (loads the kit's `theme.js`). Version 0.1.1.
- 2026-12-23: Started by the root `compose.yaml`, which includes this module's. Its Compose project is now `hsh-hub`; settings and data stay in this folder. Containers from the old project must be removed once (see the root README, *Moving from separate stacks*).

### Added
- 2026-12-23: **Our Life**, first version.
  - A page per person per day, with photos, captions and words, saved as you go. Missed days can be filled in.
  - Pages are sealed until 5 AM the next day and lock a week after they were first saved. The Admin page can reopen one for an hour.
  - Yearbooks: year at a glance, reading through a month or the starred days, a chosen cover, closing notes, search, and a zip download.
  - Household PIN sign-in, remembered per device.
  - Original photos kept untouched, including iPhone HEIC; smaller copies for the screen.
  - Storage used and free on the hub's Admin page, with a dashboard warning when space runs low.
  - 48 tests.
