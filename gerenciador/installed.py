"""Lê os aplicativos instalados (.desktop) pelo GIO."""

from __future__ import annotations

import os
import shutil

from gi.repository import Gio

from .identity import Catalog, Entry


def catalog() -> Catalog:
    return Catalog(filter(None, map(_entry, Gio.AppInfo.get_all())))


def _entry(info) -> Entry | None:
    id = info.get_id()
    if not id:
        return None
    command = info.get_executable() or ""
    path = shutil.which(command) if command else None
    return Entry(
        id=id.removesuffix(".desktop"),
        name=info.get_name(),
        visible=not info.get_nodisplay(),
        executable=os.path.realpath(path) if path else "",
        terminal=info.get_boolean("Terminal"),
    )


def find(entry_id: str):
    try:
        return Gio.DesktopAppInfo.new(f"{entry_id}.desktop")
    except TypeError:
        return None
