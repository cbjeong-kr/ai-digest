"""Windows toast notification via PowerShell's built-in WinRT API (no extra packages).

Clicking the toast opens `open_path` with its default app (protocol activation of a file:// URI).
Failures are swallowed: a missing notification must never fail the digest run.
"""
from __future__ import annotations

import base64
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

# AppUserModelID of Windows PowerShell, registered on every Windows install, so toasts show without
# registering our own app.
APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"


def toast_xml(title: str, body: str, open_path: Path | None = None) -> str:
    launch = f" activationType=\"protocol\" launch={quoteattr(open_path.resolve().as_uri())}" if open_path else ""
    return (
        f"<toast{launch}><visual><binding template=\"ToastGeneric\">"
        f"<text>{escape(title)}</text><text>{escape(body)}</text>"
        f"</binding></visual></toast>"
    )


def notify(title: str, body: str, open_path: Path | None = None) -> bool:
    if sys.platform != "win32":
        return False
    xml = toast_xml(title, body, open_path).replace("'", "''")  # PowerShell single-quote escaping
    script = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml('{xml}')
$toast = [Windows.UI.Notifications.ToastNotification]::new($doc)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{APP_ID}').Show($toast)
"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
