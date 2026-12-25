"""Permission to open the microscope: a udev rule for the logged-in user."""

import shutil
import subprocess

from .usbcam import KNOWN_IDS

RULE_PATH = "/etc/udev/rules.d/70-solderscope.rules"


def rule_text():
    lines = ["# Solderscope: let the logged-in user open i4Season USB microscopes"]
    for vid, pid in KNOWN_IDS:
        lines.append(
            f'SUBSYSTEM=="usb", ENV{{DEVTYPE}}=="usb_device", '
            f'ATTR{{idVendor}}=="{vid:04x}", ATTR{{idProduct}}=="{pid:04x}", TAG+="uaccess"')
    return "\n".join(lines) + "\n"


def script():
    """Shell script that installs the rule. Must run as root."""
    lines = ["set -e", "mkdir -p /etc/udev/rules.d", f"cat > {RULE_PATH} <<'RULE'",
             rule_text() + "RULE", f"chmod 644 {RULE_PATH}", "udevadm control --reload-rules"]
    for vid, _ in KNOWN_IDS:
        lines.append(f"udevadm trigger --action=add --subsystem-match=usb "
                     f"--attr-match=idVendor={vid:04x}")
    return "\n".join(lines) + "\n"


def can_ask():
    return shutil.which("pkexec") is not None


def grant():
    """Ask for the administrator password and install the rule.

    Returns None on success, or a sentence saying what went wrong.
    """
    try:
        res = subprocess.run(["pkexec", "/bin/sh", "-c", script()],
                             capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"Could not ask for the password: {e}"
    if res.returncode == 126:
        return "The password prompt was cancelled."
    if res.returncode:
        return res.stderr.strip() or "The rule could not be installed."
    return None
