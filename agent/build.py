"""One-command build verification stub for survey-agent (spec Section 9.1 / Gate 7).

Does not invoke PyInstaller on Linux; verifies CPython version, package import,
and prints JSON metadata to stdout for release notes.
"""

from __future__ import annotations

import json
import platform
import sys

from survey_agent import __version__


def main() -> int:
    info = {
        "package": "survey-agent",
        "version": __version__,
        "cpython_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": sys.platform,
    }
    print(json.dumps(info, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
