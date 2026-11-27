# WP Catch

A Linux desktop watchlist and ZIP downloader for WordPress plugins on GPLDL.
The initial watchlist includes Elementor Pro, JetEngine, and JetSmartFilters.
WordPress plugins and WooCommerce extensions are supported.

## Run on CachyOS

Install the system dependencies, then run the app from this directory. Use
`libnotify` for optional desktop notifications for scheduled downloads.

```bash
sudo pacman -S --needed python python-pip chromium libnotify
python -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/wp-catch
```

1. Use **Check now** to see the latest versions published in GPLDL's catalog.
   To add a plugin, choose its listing and enter its WordPress plugin folder.
   For example, JetEngine uses `jet-engine`.
2. Click **Sign in to GPLDL**. Sign in normally in the separate Chromium window,
   select **Remember Me** if available, then close that window.
3. Click **Download pending** to try your first authenticated download. ZIPs are
   saved under `<download folder>/<plugin folder>/<version>.zip`. WP Catch reads
   the plugin header inside each ZIP to check its version and retains older ZIPs.
4. Click **Enable 6-hour checks** to run a systemd user timer. Select **Download
   automatically during scheduled checks** to let the timer also download ZIPs.
   The timer runs without the app window while your user service manager is
   active. Closing your laptop or shutting down pauses work until it is running
   again. Use **Disable checks** before moving or removing the virtual environment.

If GPLDL requires an interactive sign-in or membership step, use **Sign in to
GPLDL** and retry. WP Catch uses the site's regular download link. Its dedicated
Chromium profile keeps the session on your computer. The ZIPs are stored locally
for review and can be used with your usual WordPress update workflow.

## Background check status

```bash
systemctl --user list-timers wp-catch.timer
journalctl --user -u wp-catch.service -n 30
```

The watchlist is stored under `${XDG_CONFIG_HOME:-~/.config}/wp-catch/`, and the
Chromium profile under `${XDG_DATA_HOME:-~/.local/share}/wp-catch/`.
