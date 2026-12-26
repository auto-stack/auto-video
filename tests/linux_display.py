"""Run screenshot tests in a private X11 session of known dimensions."""

import os
from pathlib import Path
import sys


def use_test_display():
    if not os.environ.pop("_AUTO_VIDEO_XVFB", ""):
        os.environ["_AUTO_VIDEO_XVFB"] = "1"
        os.environ.pop("WAYLAND_DISPLAY", None)
        os.environ["XDG_SESSION_TYPE"] = "x11"
        os.execvp("xvfb-run", ["xvfb-run", "-a", "-s", "-screen 0 1280x800x24 -noreset",
                               sys.executable, *sys.argv])
    software = Path("/usr/share/vulkan/icd.d/lvp_icd.json")
    if software.exists():
        os.environ.setdefault("VK_DRIVER_FILES", str(software))
