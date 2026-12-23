"""Descobre a qual aplicativo cada processo pertence.

O Linux não tem um conceito único de "aplicativo". As pistas, da mais forte para
a mais fraca: o grupo (cgroup) que a área de trabalho cria ao abrir um app, o
executável conhecido por um arquivo .desktop e, por fim, quem é o processo pai.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from .kernel import Process
from .model import Group

DOCKER_KEY = "docker"

_CONTAINER = re.compile(r"(?:docker-|/docker/)([0-9a-f]{64})")
_DOCKER_SERVICE = re.compile(r"/(?:docker|containerd)\.service")
_ESCAPE = re.compile(r"\\x([0-9a-f]{2})")
_UNIT_PATTERNS = (
    re.compile(r"^app-(?P<id>.+?)@(?P<launch>autostart|[^@]*)\.service$"),
    re.compile(r"^app-(?P<id>.+)-(?P<launch>[^-]+)\.scope$"),
    re.compile(r"^app-(?P<id>.+)\.slice$"),
    re.compile(r"^dbus-:[\d.]+-(?P<id>.+)@\d+\.service$"),
    re.compile(r"^snap\.(?P<id>[^.]+)\."),
)
_LAUNCHERS = ("gnome-", "flatpak-", "KDE-", "dde-", "cosmic-")
_GENERIC_DIRS = {"/usr/bin", "/bin", "/usr/local/bin", "/usr/sbin", "/usr/lib", "/usr/libexec"}
_INTERPRETERS = re.compile(
    r"^(?:env|(?:ba|da|z|fi)?sh|python[\d.]*|node|perl|ruby|java|gjs(?:-console)?|flatpak|snap|gapplication|xdg-open|pkexec)$"
)
_SOUND = {"pipewire", "pipewire-pulse", "wireplumber", "pulseaudio"}


@dataclass(frozen=True, slots=True)
class Entry:
    """Um aplicativo instalado, segundo o arquivo .desktop."""

    id: str
    name: str
    visible: bool
    executable: str  # caminho absoluto, já sem links simbólicos
    terminal: bool = False


@dataclass(frozen=True, slots=True)
class Identity:
    key: str
    name: str
    group: Group
    entry_id: str | None = None


DOCKER = Identity(DOCKER_KEY, "Docker", Group.BACKGROUND)
DESKTOP = Identity("linux:desktop", "Área de trabalho", Group.LINUX)
SOUND = Identity("linux:sound", "Som", Group.LINUX)
SERVICES = Identity("linux:services", "Serviços do sistema", Group.LINUX)


class Catalog:
    def __init__(self, entries: Iterable[Entry]):
        self._by_id: dict[str, Entry] = {}
        self._by_executable: dict[str, Entry] = {}
        self._by_directory: dict[str, Entry] = {}
        # Os visíveis vêm primeiro e ficam com a vaga quando dois disputam.
        for entry in sorted(entries, key=lambda e: not e.visible):
            self._by_id.setdefault(entry.id.lower(), entry)
            if not entry.visible or entry.terminal or not entry.executable:
                continue
            directory, base = os.path.split(entry.executable)
            if _INTERPRETERS.match(base):
                continue
            self._by_executable.setdefault(entry.executable, entry)
            if directory not in _GENERIC_DIRS:
                self._by_directory.setdefault(directory, entry)

    def by_id(self, id: str) -> Entry | None:
        return self._by_id.get(id.lower())

    def by_executable(self, path: str) -> Entry | None:
        return self._by_executable.get(path) or self._by_directory.get(os.path.dirname(path))


@dataclass(frozen=True, slots=True)
class Unit:
    app_ids: tuple[str, ...]  # candidatos, do mais específico para o menos
    launch: str  # igual em todos os grupos criados pela mesma abertura


def app_unit(cgroup: str) -> Unit | None:
    for part in reversed(cgroup.split("/")):
        for pattern in _UNIT_PATTERNS:
            if match := pattern.match(part):
                name = _ESCAPE.sub(lambda m: chr(int(m[1], 16)), match["id"])
                short = next((name[len(l):] for l in _LAUNCHERS if name.startswith(l)), None)
                launch = match.groupdict().get("launch") or part
                return Unit((short, name) if short else (name,), launch)
    return None


def container_id(cgroup: str) -> str | None:
    match = _CONTAINER.search(cgroup)
    return match[1] if match else None


def identify(
    processes: Mapping[int, Process],
    catalog: Catalog,
    executable: Callable[[Process], str],
) -> dict[int, Identity]:
    units = {p.pid: app_unit(p.cgroup) for p in processes.values()}
    launched = _entries_by_launch(units.values(), catalog)
    known: dict[int, Identity] = {}

    def from_entry(entry: Entry, launch: str | None, path: str) -> Identity:
        if not entry.visible and _is_system_path(path):
            return DESKTOP
        hidden = not entry.visible or (launch is not None and _autostarted(launch, processes))
        # A chave é o nome: o Chrome instala dois .desktop para o mesmo aplicativo.
        return Identity(
            f"app:{entry.name}", entry.name, Group.BACKGROUND if hidden else Group.OPEN, entry.id
        )

    def resolve(p: Process, trail: frozenset[int]) -> Identity:
        if p.pid in known:
            return known[p.pid]
        unit, path = units[p.pid], executable(p)
        if container_id(p.cgroup) or _DOCKER_SERVICE.search(p.cgroup):
            found = DOCKER
        elif unit and (entry := launched.get(unit.launch)):
            found = from_entry(entry, unit.launch, path)
        elif entry := catalog.by_executable(path):
            found = from_entry(entry, None, path)
        else:
            parent = processes.get(p.ppid)
            inherited = (
                resolve(parent, trail | {p.pid}) if parent and p.ppid not in trail else None
            )
            if inherited and inherited.group != Group.LINUX and inherited != DOCKER:
                found = inherited
            else:
                found = _without_app(p, path)
        known[p.pid] = found
        return found

    for p in processes.values():
        resolve(p, frozenset())
    return known


def _entries_by_launch(units: Iterable[Unit | None], catalog: Catalog) -> dict[str, Entry]:
    best: dict[str, Entry] = {}
    for unit in units:
        entry = unit and next(filter(None, map(catalog.by_id, unit.app_ids)), None)
        if entry and (unit.launch not in best or entry.visible > best[unit.launch].visible):
            best[unit.launch] = entry
    return best


def _autostarted(launch: str, processes: Mapping[int, Process]) -> bool:
    if launch == "autostart":
        return True
    root = processes.get(int(launch)) if launch.isdigit() else None
    parent = processes.get(root.ppid) if root else None
    return bool(parent and parent.comm.startswith("gnome-session"))


def _is_system_path(path: str) -> bool:
    return path.startswith(("/usr/libexec/", "/usr/lib/"))


def _without_app(p: Process, path: str) -> Identity:
    if p.comm in _SOUND:
        return SOUND
    if p.uid < 1000 or "/system.slice/" in p.cgroup:
        return SERVICES
    base = os.path.basename(path)
    if "/session.slice/" in p.cgroup or p.comm.startswith(("gnome-session", "systemd", "(sd-pam")):
        return DESKTOP
    # Sem caminho: programa protegido do sistema, como o que guarda as senhas.
    if not path or (path.startswith("/usr/") and not _INTERPRETERS.match(base)):
        return DESKTOP
    unit = p.cgroup.rpartition("/")[2]
    name = unit.removesuffix(".service") if unit.endswith(".service") else base or p.comm
    return Identity(f"bg:{name}", name, Group.BACKGROUND)
