from __future__ import annotations

from functools import lru_cache

from gi.repository import Gio

from .. import identity, installed
from ..model import App, Group

_BY_KEY = {
    identity.DOCKER_KEY: "package-x-generic-symbolic",
    identity.DESKTOP.key: "video-display-symbolic",
    identity.SOUND.key: "audio-speakers-symbolic",
    identity.SERVICES.key: "system-run-symbolic",
}
CONTAINER = Gio.ThemedIcon.new("package-x-generic-symbolic")


def for_app(app: App) -> Gio.Icon:
    fallback = "computer-symbolic" if app.group == Group.LINUX else "application-x-executable-symbolic"
    return _icon(app.entry_id, _BY_KEY.get(app.key, fallback))


@lru_cache(maxsize=512)
def _icon(entry_id: str | None, fallback: str) -> Gio.Icon:
    entry = installed.find(entry_id) if entry_id else None
    return entry and entry.get_icon() or Gio.ThemedIcon.new(fallback)
