"""Use the current user's interactive Windows Task Scheduler session."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$user = [Security.Principal.WindowsIdentity]::GetCurrent()
$name = 'WP Catch ' + $user.User.Value
$task = Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -eq $name }
if ($env:WPC_ACTION -eq 'status') {
    if ($task -and $task.State -ne 'Disabled') { 'Enabled' } else { 'Disabled' }
} elseif ($env:WPC_ACTION -eq 'disable') {
    if ($task) { Unregister-ScheduledTask -InputObject $task -Confirm:$false }
} else {
    $action = New-ScheduledTaskAction -Execute $env:WPC_PYTHON -Argument '-m wp_catch --scheduled'
    $span = New-TimeSpan -Hours ([int]$env:WPC_HOURS)
    $trigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).Add($span)) -RepetitionInterval $span
    $principal = New-ScheduledTaskPrincipal -UserId $user.Name -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
}
"""


def task(action, hours=6):
    python = Path(sys.executable).with_name("pythonw.exe")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
        env=dict(os.environ, WPC_ACTION=action, WPC_PYTHON=str(python), WPC_HOURS=str(hours)),
        capture_output=True,
        timeout=30,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").strip() or "Task Scheduler unavailable.")
    return result.stdout.decode(errors="replace").strip()


def notify(title, message):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon

    app = QApplication.instance() or QApplication([])
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(QIcon(str(Path(__file__).with_name("icon.png"))), app)
        tray.show()
        tray.showMessage(title, message)
        loop = QEventLoop()
        QTimer.singleShot(3000, loop.quit)
        loop.exec()
        tray.hide()
