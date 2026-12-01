# WP Catch

A desktop watchlist and ZIP downloader for WordPress plugins and themes on GPLDL.
The watchlist supports WordPress plugins, themes, and WooCommerce extensions.

WP Catch is an independent client for GPLDL. Plugin and theme ZIPs are downloaded
to your computer, and the repository contains the application source.

## Run on Linux

Use Python 3.11 or newer and a graphical desktop supported by PySide6.
Install Git and Python with `venv` and `pip` using your distribution's package manager.

| Distribution | Install the prerequisites |
| --- | --- |
| Arch Linux / CachyOS | `sudo pacman -S --needed git python python-pip` |
| Debian 12+ / Ubuntu 24.04+ | `sudo apt install git python3 python3-venv python3-pip` |
| Fedora | `sudo dnf install git python3 python3-pip` |

Then clone the repository, install the app, and launch it:

```bash
git clone https://github.com/Mi0card/wp-catch.git
cd wp-catch
python3 -m venv .venv
.venv/bin/python -m pip install .
./start.sh
```

If Qt reports a missing XCB cursor library, install `libxcb-cursor0` on Debian
or Ubuntu, or `xcb-util-cursor` on Arch or Fedora. See the
[Qt Linux requirements](https://doc.qt.io/qt-6/linux-requirements.html).

For optional desktop notifications, install `libnotify` on Arch or Fedora, or
`libnotify-bin` on Debian or Ubuntu. Scheduled checks require a systemd user
session. Manual checks and downloads work independently of the timer.

## Using WP Catch

The watchlist starts empty on the first launch.

1. Add a plugin or theme by selecting its GPLDL listing. Use **Check all** to
   see the latest versions published in GPLDL's catalog. To add several at once,
   use **Import…**, then paste names or load a text file. Enter one GPLDL
   listing name or short product name per line. Use `Name | Subfolder` to group
   downloads and prefix comment lines with `#`. Review the matches before
   adding them. Duplicate, unmatched and ambiguous entries are shown separately.
2. Under **Settings**, click **Sign in to GPLDL** and enter your GPLDL credentials. The app sends
   them to GPLDL over HTTPS and saves the session cookie locally. It does not
   store your password. Status below the sign-in button shows whether GPLDL
   accepts the current session.
3. Click **Download pending** to try your first authenticated download. ZIPs are
   saved under `<download folder>/<optional subfolder>/<WordPress folder>-<version>.zip`.
   WP Catch detects the WordPress folder from the ZIP and checks the version in
   the plugin header or the theme’s `style.css`. Right-click a listing and choose
   **Edit…** to change it, its optional download folder override, or its subfolder. An override
   replaces the default download folder. The subfolder, if set, goes inside it.
   The column headed by a folder with a redirect arrow shows a dot when an entry uses a custom
   location. Hover over the dot to see the path. Folder changes apply to future
   downloads. Existing ZIPs stay where they are, and WP Catch recognizes older
   downloads in plugin folders. Listings that show **Donate** instead of
   **Download** still get version checks and display **Premium GPLDL membership
   required**. If a saved ZIP is deleted, the entry becomes
   pending again. Right-click an entry to edit it, check it once, download the
   latest ZIP again, show its ZIP in the file manager, or remove the entry.
   Use the **Catalog** filter to show **All**, **Plugins**, **Themes**, or
   **WooCommerce**. **Check all** checks the whole watchlist regardless of the
   filter. Under **Settings**, choose separate download folders for plugins,
   themes, and WooCommerce extensions. WooCommerce extensions use the plugins
   folder until you choose a separate location. The buttons below the list open
   the corresponding download folders.
4. On Linux with systemd, open **Settings → Scheduled checks**, choose an
   interval, and click **Enable / apply schedule**. Choose **Download new ZIPs
   after a scheduled check** to enable automatic downloads. Scheduled checks
   run while your user service manager is active. The status shows whether the
   timer is enabled and running. Use **Disable schedule** before moving or
   removing the virtual environment.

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

Windows supports manual checks and downloads. Scheduled checks use systemd
on Linux. Windows keeps the watchlist in `%APPDATA%\WP Catch` and the GPLDL
session in `%LOCALAPPDATA%\WP Catch`.

## Launch after installation

Run `./start.sh` from the checkout, or run it by absolute path from elsewhere.
It launches the app from the checkout's existing `.venv`.

Open **Settings → Appearance → Theme** to choose **System**, **Light**, or
**Dark**. The change applies immediately and is saved between launches. **System**
uses the appearance provided by your desktop and is the default.

Open **Settings → System tray** to control **Minimize to tray** and **Close to
tray** separately. Minimize to tray is on by default. Click the tray icon or
choose **Open WP Catch** to restore the window, and choose **Quit** to exit.
WP Catch remembers the window size and column layout between launches.

## Update history

Open **History…** for all entries, or right-click a plugin or theme and choose
**Update history…** for that entry. WP Catch records version changes it observes
and successful ZIP downloads, including scheduled downloads. Dates are when
WP Catch observed the change or saved the ZIP. History stays on your computer
and includes events recorded after you update to this version.

## Background check status

```bash
systemctl --user list-timers wp-catch.timer
journalctl --user -u wp-catch.service -n 30
```

The watchlist is stored under `${XDG_CONFIG_HOME:-~/.config}/wp-catch/`, and the
GPLDL session under `${XDG_DATA_HOME:-~/.local/share}/wp-catch/`.

## License

WP Catch is available under the [MIT License](LICENSE). Downloaded packages
retain their own licenses.
