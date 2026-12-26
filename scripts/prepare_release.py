#!/usr/bin/env python3
"""Bind desktop package version and signed updater channel to a SemVer tag.

Does not access signing credentials or publish releases.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

TAG = re.compile(
    r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
)


def release_metadata(tag: str) -> tuple[str, bool]:
    match = TAG.fullmatch(tag)
    if not match:
        raise ValueError("Release tag must be v-prefixed SemVer")
    pre = match.group(4)
    if pre and any(part.isdigit() and len(part) > 1 and part[0] == "0" for part in pre.split(".")):
        raise ValueError("Numeric prerelease components must not have leading zeros")
    return tag[1:], pre is not None


def main() -> None:
    version, prerelease = release_metadata(os.environ["GITHUB_REF_NAME"])
    root = Path(__file__).resolve().parents[1]
    feed_channel = "prerelease" if prerelease else "stable"
    override = {
        "version": version,
        "plugins": {
            "updater": {
                "endpoints": [
                    f"https://raw.githubusercontent.com/wowc8/atc/updater-feed/{feed_channel}.json"
                ]
            }
        },
    }
    (root / ".generated-release-config.json").write_text(json.dumps(override) + "\n")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        output.write(f"prerelease={str(prerelease).lower()}\n")


if __name__ == "__main__":
    main()
