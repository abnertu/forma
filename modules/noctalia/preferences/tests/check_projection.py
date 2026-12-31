# pyright: standard
"""The built home merges the reviewed preferences into its baseline."""

import json
import os
import tomllib
from pathlib import Path

INPUTS = json.loads(os.environ["TEST_INPUTS"])


def projected(name: str) -> Path:
    return Path(INPUTS[name], "home-files/.config/noctalia/config.toml")


baseline = tomllib.loads(projected("baseline").read_text())
merged = tomllib.loads(projected("merged").read_text())
assert baseline and merged.keys() >= baseline.keys(), (baseline, merged)
assert merged["bar"]["default"]["position"] == "bottom"
assert merged["theme"] == baseline["theme"]
assert not projected("disabled").is_symlink()
