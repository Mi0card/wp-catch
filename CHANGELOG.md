# WP Catch changelog

## 1.0.0

- Separate plain-text import from JSON transfer and test the main window in light and dark modes.
- Write systemd units atomically and query scheduler status only while Settings is open.
- Add Windows and Linux test jobs, setup and upgrade guidance, and interface screenshots.

## 0.9.0

- Export and merge watchlists, optionally restoring absolute folders. Sign out locally.
- Review superseded ZIPs before deleting them. Keep untracked files.
- Add Windows Task Scheduler support and notify on newly pending updates.

## 0.8.0

- Move settings, dialogs, watchlist and appearance into separate modules.
- Cache public names for fifteen minutes, reduce disk polling and keep 5,000 history events.

## 0.7.0

- Check server sessions, archive integrity and conflicting file names.
- Validate the watchlist and keep a recovery copy.

## 0.6.9

- Distinguish premium-only listings from downloadable updates.
- Filter by status, search by name, count pending items and cancel downloads in progress.
