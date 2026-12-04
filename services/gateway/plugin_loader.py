from __future__ import annotations

import os
from importlib import import_module

from .plugins import CatalogError

REGISTRY = {
    "hr": (".plugins_hr", "HR_PLUGIN"),
    "testkit": (".plugins_testkit", "TEST_PLUGIN"),
    "sample": (".plugins_sample", "SAMPLE_PLUGIN"),
}


def load_plugins():
    names = [name.strip() for name in os.getenv("AVATAR2_PLUGINS", "hr").split(",") if name.strip()]
    for name, flag in (
        ("testkit", "AVATAR2_ENABLE_TEST_PLUGIN"),
        ("sample", "AVATAR2_ENABLE_SAMPLE_PLUGIN"),
    ):
        if os.getenv(flag, "").strip() == "1" and name not in names:
            names.append(name)

    plugins = []
    for name in names:
        if name not in REGISTRY:
            raise CatalogError(f"unknown plugin: {name!r}")
        module, attr = REGISTRY[name]
        plugins.append(getattr(import_module(module, __package__), attr))
    return plugins
