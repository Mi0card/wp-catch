# WP Catch

A desktop watchlist and ZIP downloader for WordPress plugins and themes on GPLDL.
The initial watchlist includes Elementor Pro, JetEngine, and JetSmartFilters.
The watchlist supports the WordPress plugins, WordPress themes, and WooCommerce extensions catalogs.

## Run on CachyOS

Install the system dependencies, then run the app from this directory. Use
`libnotify` for optional desktop notifications for scheduled downloads.

```bash
sudo pacman -S --needed python python-pip libnotify
python -m venv .venv
.venv/bin/python -m pip install .
./start.sh
```

1. Use **Check now** to see the latest versions published in GPLDL's catalog.
   Add a plugin or theme by selecting its GPLDL listing. To add several at once,
   use **Import list…**, then paste names or load a text file. Enter one GPLDL
   listing name or short product name per line. Use `Name | Subfolder` to group
   downloads and prefix comment lines with `#`. Review the matches before
   adding them. Duplicate, unmatched and ambiguous entries are shown separately.
2. Click **Sign in to GPLDL** and enter your GPLDL credentials. The app sends
   them to GPLDL over HTTPS and saves the session cookie locally. It does not
   store your password.
3. Click **Download pending** to try your first authenticated download. ZIPs are
   saved under `<download folder>/<optional subfolder>/<WordPress folder>-<version>.zip`.
   WP Catch detects the WordPress folder from the ZIP and checks the version in
   the plugin header or the theme’s `style.css`. Use **Edit selected** to change a
   listing, its optional download folder override, or its subfolder. An override
   replaces the tab's download folder. The subfolder, if set, goes inside it.
   The **Folder override** column shows custom locations. Folder changes and
   the new ZIP filename apply to future downloads. Existing ZIPs stay where they
   are, and WP Catch still recognizes older downloads saved in plugin folders. The **Plugins** tab includes WooCommerce
   extensions. Use the **Themes** tab for themes. Each tab has its own
   **Choose folder…** and **Open folder** controls. The default themes folder
   is `Themes` inside the existing download folder. Drag column dividers to
   resize them, or click a column heading to sort. The app remembers each
   table's layout. Right-click an entry to edit it, check it once, download its
   ZIP, or remove it from the watchlist after confirmation.
4. On Linux with systemd, click **Enable 6-hour checks** to run a systemd user timer. Select **Download
   automatically during scheduled checks** to let the timer also download ZIPs.
   The timer runs without the app window while your user service manager is
   active. Closing your laptop or shutting down pauses work until it is running
   again. The status beside the buttons shows whether the timer is enabled and
   running. Use **Disable checks** before moving or removing the virtual environment.

If the session expires, use **Sign in to GPLDL** again. If GPLDL asks for a
browser-only verification or your membership cannot access a listing, check the
listing on the GPLDL site. The ZIPs are stored locally for review and can be used
with your usual WordPress update workflow.

If you're upgrading from 0.1.0, run `.venv/bin/python -m pip install --upgrade .`
after pulling the update, then sign in again to create the new session. The
watchlist, timer and existing ZIPs carry over. The app works without Chromium
or Playwright.

## Run on Windows

Install Python 3.11 or newer, then open PowerShell in the WP Catch checkout and run:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\start.ps1
```

If PowerShell blocks scripts on your computer, launch directly with
`.\.venv\Scripts\wp-catch.exe`. To update an existing installation, pull the
latest source and run `.\.venv\Scripts\python.exe -m pip install --upgrade .`.

Windows supports manual checks and downloads. The six-hour timer uses systemd
on Linux. Windows keeps the watchlist in `%APPDATA%\WP Catch` and the GPLDL
session in `%LOCALAPPDATA%\WP Catch`.

## Launch after installation

Run `./start.sh` from the checkout, or run it by absolute path from elsewhere.
It launches the app from the checkout's existing `.venv`.

The window's minimize button hides WP Catch in the system tray when your desktop
has one. Click the tray icon or choose **Open WP Catch** to restore the window.
WP Catch remembers your window size between launches. To exit, close the window
or choose **Quit** from the tray menu. On desktops
without a tray, minimize works normally.

## Background check status

```bash
systemctl --user list-timers wp-catch.timer
journalctl --user -u wp-catch.service -n 30
```

The watchlist is stored under `${XDG_CONFIG_HOME:-~/.config}/wp-catch/`, and the
GPLDL session under `${XDG_DATA_HOME:-~/.local/share}/wp-catch/`.
