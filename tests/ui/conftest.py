"""Runs the UI tests without a display, so they never touch the real clipboard or screen."""

from __future__ import annotations

import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"
