"""Non-networked license-check and update-check hook stubs (spec Sections 6.6, 9.5).

No telemetry or phone-home requests are permitted in pre-commercial builds.
"""

from __future__ import annotations

from typing import Any


def check_license_stub() -> dict[str, Any]:
    """Return pre-commercial offline license status without making any network call."""
    return {
        "mode": "pre_commercial_offline",
        "network_called": False,
        "status": "STUB_OK",
    }


def check_update_stub() -> dict[str, Any]:
    """Return offline update-check stub status without making any network call."""
    return {
        "mode": "pre_commercial_offline",
        "network_called": False,
        "update_available": False,
        "status": "STUB_OK",
    }
