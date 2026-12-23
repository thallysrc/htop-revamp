"""Traduz medições em português claro. Só funções puras: recebe fotos, devolve texto."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum

from .model import App, Container, Group, Snapshot, Usage

KB, MB, GB = 1024, 1024**2, 1024**3
WINDOW = 60  # segundos de história mostrados na tela

_RAM_JUMP = 300 * MB
_CPU_BURST = 15.0
_DISK_BURST = 10 * MB
_MAX_CHANGES = 4


class Resource(Enum):
    MEMORY = "Memória"
    CPU = "Processador"
    DISK = "Disco"
    NETWORK = "Rede"


def number(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _short(value: float) -> str:
    return f"{value:.0f}" if value >= 100 else number(value)


def size(value: float) -> str:
    if value >= 1000 * MB:
        return f"{_short(value / GB)} GB"
    if value >= MB or value <= 0:
        return f"{value / MB:.0f} MB"
    return "< 1 MB"


def rate(value: float) -> str:
    if value >= MB:
        return f"{_short(value / MB)} MB/s"
    if value >= KB:
        return f"{value / KB:.0f} KB/s"
    return "Sem uso"


def percent(value: float) -> str:
    if 0.05 <= value < 0.95:
        return f"{number(value)}%"
    return f"{value:.0f}%"


def duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "menos de 1 minuto"
    minutes, hours, days = seconds // 60, seconds // 3600, seconds // 86400
    if hours < 1:
        return f"{minutes} min"
    if days < 1:
        return f"{hours} h {minutes % 60} min"
    return "1 dia" if days == 1 else f"{days} dias"


def processes(count: int) -> str:
    return "1 processo" if count == 1 else f"{count} processos"


def ram_percent(s: Snapshot) -> float:
    return s.total.ram / s.ram_size * 100


def is_memory_tight(s: Snapshot) -> bool:
    return ram_percent(s) >= 85 or bool(s.waits and s.waits.memory >= 10)


def is_cpu_full(history: Sequence[Snapshot]) -> bool:
    """Média curta: um pico de dois segundos é normal e não merece alarme."""
    recent = history[-5:]
    return sum(s.total.cpu for s in recent) / len(recent) >= 85


@dataclass(frozen=True, slots=True)
class Change:
    ago: int
    who: str
    what: str
    resource: Resource


def changes(history: Sequence[Snapshot]) -> list[Change]:
    """O que mudou na janela de história, do mais recente para o mais antigo."""
    if len(history) < 2:
        return []
    now, first = history[-1], history[0]
    found: list[Change] = []

    def ago(s: Snapshot) -> int:
        return round(now.at - s.at)

    keys = {a.key: a for s in history for a in s.apps if a.group != Group.LINUX}
    for key, app in keys.items():
        track = [(s, a.usage) for s in history if (a := s.app(key))]
        opened, closed = first.app(key) is None, now.app(key) is None
        if app.group == Group.OPEN and closed:
            found.append(Change(ago(track[-1][0]), app.name, "foi fechado.", Resource.MEMORY))
            continue
        if app.group == Group.OPEN and opened:
            found.append(Change(ago(track[0][0]), app.name, "foi aberto.", Resource.MEMORY))
        elif not opened and not closed:
            delta = track[-1][1].ram - track[0][1].ram
            if abs(delta) >= _RAM_JUMP:
                sign = 1 if delta > 0 else -1
                step = max(range(1, len(track)), key=lambda i: sign * (track[i][1].ram - track[i - 1][1].ram))
                verb = "passou a usar mais" if delta > 0 else "devolveu"
                found.append(
                    Change(ago(track[step][0]), app.name, f"{verb} {size(abs(delta))} de memória.", Resource.MEMORY)
                )
        found += filter(None, (
            _burst(track, ago, app.name, lambda u: u.cpu, _CPU_BURST, "do processador", percent, Resource.CPU),
            _burst(track, ago, app.name, lambda u: u.disk, _DISK_BURST, "no disco", rate, Resource.DISK),
        ))
    return sorted(found, key=lambda c: c.ago)[:_MAX_CHANGES]


def _burst(track, ago, name, value, minimum, where, fmt, resource) -> Change | None:
    """Um pico só é notícia se destoa do que o aplicativo costuma usar."""
    values = [value(u) for _, u in track]
    peak = max(values)
    usual = sorted(values)[len(values) // 2]
    if peak < minimum or peak < 2 * usual:
        return None
    when = track[values.index(peak)][0]
    return Change(ago(when), name, f"chegou a usar {fmt(peak)} {where}.", resource)


@dataclass(frozen=True, slots=True)
class Series:
    key: str
    name: str
    values: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class View:
    """Tudo o que a aba Desempenho mostra sobre um recurso."""

    title: str
    value: str
    note: str
    times: tuple[float, ...]  # segundos atrás, do mais antigo para o mais novo
    series: tuple[Series, ...]
    totals: tuple[float, ...]
    top: float  # fim da escala
    ticks: tuple[float, ...]
    format: Callable[[float], str]


OTHERS = "others"
_USAGE: dict[Resource, Callable[[Usage], float]] = {
    Resource.MEMORY: lambda u: u.ram,
    Resource.CPU: lambda u: u.cpu,
    Resource.DISK: lambda u: u.disk,
}


def _speed(value: float) -> str:
    return rate(value) if value >= KB else "0 KB/s"


def view(history: Sequence[Snapshot], resource: Resource) -> View:
    now = history[-1]
    times = tuple(now.at - s.at for s in history)
    if resource is Resource.NETWORK:
        series = (
            Series("received", "Recebendo", tuple(s.received for s in history)),
            Series("sent", "Enviando", tuple(s.sent for s in history)),
        )
        totals = tuple(s.received + s.sent for s in history)
    else:
        pick = _USAGE[resource]
        totals = tuple(pick(s.total) for s in history)
        series = _ranked(history, pick, totals)

    fmt, note = _speed, ""
    if resource is Resource.MEMORY:
        fmt, scale = size, _scale(now.ram_size, _ram_step(now.ram_size))
        note = f"de {size(now.ram_size)}, swap {size(now.total.swap)}"
    elif resource is Resource.CPU:
        fmt, scale = percent, _scale(100.0)
    else:
        scale = _scale(nice_top(max(totals), MB if resource is Resource.NETWORK else 10 * MB))
    return View(
        title=resource.value, value=fmt(totals[-1]), note=note,
        times=times, series=series, totals=totals, format=fmt, **scale,
    )


def _ranked(history, pick, totals) -> tuple[Series, ...]:
    """Os três maiores na média do minuto e a soma do resto.

    Usar a média evita que as cores do gráfico troquem de dono a cada segundo.
    """
    tracks: dict[str, list[float]] = {}
    names: dict[str, str] = {}
    for i, s in enumerate(history):
        for app in s.apps:
            if app.group != Group.LINUX:
                tracks.setdefault(app.key, [0.0] * len(history))[i] = pick(app.usage)
                names[app.key] = app.name
    top = sorted(tracks, key=lambda k: -sum(tracks[k]))[:3]
    series = [Series(k, names[k], tuple(tracks[k])) for k in top if sum(tracks[k]) > 0]
    rest = tuple(
        max(0.0, total - sum(s.values[i] for s in series)) for i, total in enumerate(totals)
    )
    return (*series, Series(OTHERS, "Todos os outros", rest))


def _scale(top: float, step: float | None = None) -> dict:
    step = step or top / 4
    marks = [i * step for i in range(int(top / step) + 1) if i * step < top - step * 0.3]
    return {"top": top, "ticks": (*marks, top)}


def _ram_step(ram: float) -> float:
    return max(GB / 2, 2 ** round(math.log2(ram / GB / 4)) * GB)


def tick_label(value: float, fmt: Callable[[float], str]) -> str:
    return fmt(value).replace(",0 ", " ") if value else "0"


def nice_top(value: float, minimum: float) -> float:
    """Fim de escala redondo, com folga, para o gráfico não encostar no teto."""
    target = max(value * 1.1, minimum) / MB
    power = 10 ** math.floor(math.log10(target))
    return next(m * power for m in (1, 2, 4, 6, 8, 10) if m * power >= target * 0.999) * MB


def container_total(c: Container) -> int:
    return c.usage.ram + c.usage.swap
