"""Helpers that several Python tests of Forma use.

`testModules` of checks/lib.nix puts only this file on the module path. It
imports the standard library alone, because some tests run without host-engine.
"""

import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock


def load_module(name: str, path: Path) -> ModuleType:
    """Import a program file as the module `name`, also when it ran before."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # As in a normal import, the module can find itself while it runs.
    sys.modules[name] = module
    spec.loader.exec_module(module)

    return module


def load_program(name: str, path: Path, root: Path) -> ModuleType:
    """Import a program file that reads its paths below `root`."""
    with mock.patch.dict(os.environ, {"FORMA_ROOT": str(root)}):
        return load_module(name, path)


def read_calls(path: Path) -> list[Any]:
    """Return the calls that a fake program logged as JSON lines, or none
    without a log."""
    if not path.exists():
        return []

    return [json.loads(line) for line in path.read_text().splitlines()]


def running(pid: int | str) -> bool:
    """Whether the process runs. A zombie waits only for its new parent."""
    try:
        status = Path(f"/proc/{pid}/stat").read_text()
    except (FileNotFoundError, ProcessLookupError):
        # A process that ends between the open and the read gives the second.
        return False

    # The name of the program can hold spaces and brackets.
    return status.rpartition(")")[2].split()[0] not in ("Z", "X")
