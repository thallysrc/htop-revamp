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


CPU_BUSY, CPU_FULL = 50, 85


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
    if 0.05 <= value < 1:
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


@dataclass(frozen=True, slots=True)
class Verdict:
    title: str
    text: str
    alert: bool


def ram_percent(s: Snapshot) -> float:
    return s.total.ram / s.ram_size * 100


def is_memory_tight(s: Snapshot) -> bool:
    return ram_percent(s) >= 85 or bool(s.waits and s.waits.memory >= 10)


def cpu_load(history: Sequence[Snapshot]) -> float:
    """Média curta: um pico de dois segundos é normal e não merece alarme."""
    recent = history[-5:]
    return sum(s.total.cpu for s in recent) / len(recent)


def biggest(apps: Sequence[App], value: Callable[[Usage], float]) -> App | None:
    mine = [a for a in apps if a.group != Group.LINUX]
    return max(mine, key=lambda a: value(a.usage), default=None)


def verdict(history: Sequence[Snapshot]) -> Verdict:
    now = history[-1]
    cpu = cpu_load(history)
    waits = now.waits

    if is_memory_tight(now):
        top = biggest(now.apps, lambda u: u.ram)
        who = f"Quem mais usa: {top.name}, com {size(top.usage.ram)}. " if top else ""
        return Verdict(
            "A memória está quase cheia",
            f"{who}Restam {size(now.ram_size - now.total.ram)} de {size(now.ram_size)}.",
            True,
        )
    if cpu >= CPU_FULL:
        top = biggest(now.apps, lambda u: u.cpu)
        who = f"Quem mais usa: {top.name}, com {percent(top.usage.cpu)}." if top else ""
        return Verdict("O processador está no limite", who, True)
    if waits and waits.disk >= 20:
        top = biggest(now.apps, lambda u: u.disk)
        who = (
            f" Quem mais usa: {top.name}, com {rate(top.usage.disk)}."
            if top and top.usage.disk >= MB
            else ""
        )
        return Verdict(
            "O disco está segurando o computador",
            f"Os programas passaram {percent(waits.disk)} do último minuto esperando por ele.{who}",
            True,
        )
    if max(cpu, now.total.cpu) >= CPU_BUSY:
        top = biggest(now.apps, lambda u: u.cpu)
        who = f"Quem mais usa: {top.name}, com {percent(top.usage.cpu)}. " if top else ""
        return Verdict("O processador está trabalhando", f"{who}Ainda há folga.", False)
    return Verdict(
        "O computador está folgado",
        f"Nenhum aplicativo está pesando agora. "
        f"Há {size(now.ram_size - now.total.ram)} de memória livres para usar.",
        False,
    )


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
    text: str
    value: str
    subtitle: str
    status: str
    table_title: str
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
        busy = totals[-1] >= MB
        return View(
            title="A rede está em uso" if busy else "A rede está tranquila",
            text="O Linux só mostra a rede de cada aplicativo com permissão de administrador. Aqui aparece o total.",
            value=_speed(totals[-1]),
            subtitle="somando ida e volta",
            status="Em uso" if busy else "Tranquila",
            table_title="Como a rede está sendo usada",
            times=times, series=series, totals=totals,
            format=_speed, **_scale(nice_top(max(totals), MB)),
        )

    pick = _USAGE[resource]
    totals = tuple(pick(s.total) for s in history)
    common = {"times": times, "series": _ranked(history, pick, totals), "totals": totals}

    if resource is Resource.MEMORY:
        tight = is_memory_tight(now)
        part = ram_percent(now)
        return View(
            title="A memória está quase cheia" if tight else "A memória está tranquila",
            text="Quando ela acaba, o Linux passa a usar o disco no lugar. O disco é bem mais lento, e aí o computador fica lento."
            if tight
            else f"O que não coube ou ficou parado foi para o disco (swap): {size(now.total.swap)}."
            if now.total.swap >= 100 * MB
            else "Há espaço de sobra para abrir mais aplicativos.",
            value=size(now.total.ram),
            subtitle=f"de {size(now.ram_size)}, {size(now.ram_size - now.total.ram)} livres",
            status="Quase cheia" if tight else "Em uso" if part >= 60 else "Folgada",
            table_title="Quem está usando a memória",
            format=size, **_scale(now.ram_size, _ram_step(now.ram_size)), **common,
        )
    if resource is Resource.CPU:
        value = totals[-1]
        load = cpu_load(history)
        status = "No limite" if load >= CPU_FULL else "Em uso" if max(load, value) >= CPU_BUSY else "Folgado"
        return View(
            title={"No limite": "O processador está no limite", "Em uso": "O processador está trabalhando"}.get(
                status, "O processador está folgado"
            ),
            text="Há força de sobra para o que está aberto. Se algo parece lento agora, a causa é outra."
            if status == "Folgado"
            else "Veja abaixo quem está pedindo mais trabalho dele.",
            value=percent(value), subtitle="da capacidade total", status=status,
            table_title="Quem está usando o processador",
            format=percent, **_scale(100.0), **common,
        )
    value = totals[-1]
    stuck = bool(now.waits and now.waits.disk >= 20)
    busy = value >= MB
    return View(
        title="O disco está segurando o computador" if stuck
        else "O disco está em uso" if busy else "O disco está tranquilo",
        text="Os programas estão esperando o disco terminar." if stuck
        else "Ler e gravar arquivos é normal. Só preocupa quando os programas ficam esperando.",
        value=_speed(value), subtitle="lendo e gravando",
        status="Sobrecarregado" if stuck else "Em uso" if busy else "Tranquilo",
        table_title="Quem está usando o disco",
        format=_speed, **_scale(nice_top(max(totals), 10 * MB)), **common,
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
