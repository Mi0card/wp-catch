# WP Catch

A Linux desktop watchlist and ZIP downloader for WordPress plugins and themes on GPLDL.
The initial watchlist includes Elementor Pro, JetEngine, and JetSmartFilters.
The watchlist supports the WordPress plugins, WordPress themes, and WooCommerce extensions catalogs.

## Run on CachyOS

Install the system dependencies, then run the app from this directory. Use
`libnotify` for optional desktop notifications for scheduled downloads.

```bash
sudo pacman -S --needed python python-pip libnotify
python -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/wp-catch
```

1. Use **Check now** to see the latest versions published in GPLDL's catalog.
   To add a plugin or theme, choose its catalog and listing, then enter its
   WordPress folder name. For Bricks, choose **WordPress themes**, select
   **Bricks - Bricks WordPress Theme**, and enter `bricks`.
2. Click **Sign in to GPLDL** and enter your GPLDL credentials. The app sends
   them to GPLDL over HTTPS and saves the session cookie locally. It does not
   store your password.
3. Click **Download pending** to try your first authenticated download. ZIPs are
   saved under `<download folder>/<WordPress folder>/<version>.zip`. WP Catch
   checks the version in the plugin header or the theme’s `style.css` and retains
   older ZIPs.
4. Click **Enable 6-hour checks** to run a systemd user timer. Select **Download
   automatically during scheduled checks** to let the timer also download ZIPs.
   The timer runs without the app window while your user service manager is
   active. Closing your laptop or shutting down pauses work until it is running
   again. Use **Disable checks** before moving or removing the virtual environment.

If the session expires, use **Sign in to GPLDL** again. If GPLDL asks for a
browser-only verification or your membership cannot access a listing, check the
listing on the GPLDL site. The ZIPs are stored locally for review and can be used
with your usual WordPress update workflow.

If you're upgrading from 0.1.0, run `.venv/bin/python -m pip install --upgrade .`
after pulling the update, then sign in again to create the new session. The
watchlist, timer and existing ZIPs carry over. The app works without Chromium
or Playwright.

## Background check status

```bash
systemctl --user list-timers wp-catch.timer
journalctl --user -u wp-catch.service -n 30
```

The watchlist is stored under `${XDG_CONFIG_HOME:-~/.config}/wp-catch/`, and the
GPLDL session under `${XDG_DATA_HOME:-~/.local/share}/wp-catch/`.
