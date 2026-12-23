"""O que as telas enxergam. Tudo aqui é imutável: quem mede é o Monitor."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class Group(IntEnum):
    OPEN = 0
    BACKGROUND = 1
    LINUX = 2


@dataclass(frozen=True, slots=True)
class Usage:
    cpu: float = 0.0  # % da máquina inteira, nunca passa de 100
    ram: int = 0  # bytes em uso de verdade, sem o cache de arquivos
    swap: int = 0  # bytes que o Linux tirou da memória e guardou no disco
    disk: float = 0.0  # bytes por segundo, lendo e gravando

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.cpu + other.cpu,
            self.ram + other.ram,
            self.swap + other.swap,
            self.disk + other.disk,
        )

    def remainder(self, parts: Usage) -> Usage:
        return Usage(
            max(0.0, self.cpu - parts.cpu),
            max(0, self.ram - parts.ram),
            max(0, self.swap - parts.swap),
            max(0.0, self.disk - parts.disk),
        )


@dataclass(frozen=True, slots=True)
class ProcessRef:
    """pid + início identificam um processo: o Linux reaproveita pids."""

    pid: int
    start: int
    helper: bool  # processo auxiliar que encerra junto com o principal


@dataclass(frozen=True, slots=True)
class Part:
    name: str
    count: int
    ram: int


@dataclass(frozen=True, slots=True)
class App:
    key: str
    name: str
    group: Group
    usage: Usage
    parts: tuple[Part, ...] = ()
    processes: tuple[ProcessRef, ...] = ()  # o principal é o primeiro
    since: float = 0.0  # epoch
    entry_id: str | None = None  # arquivo .desktop, de onde vem o ícone
    command: str = ""


@dataclass(frozen=True, slots=True)
class Container:
    id: str
    name: str
    project: str
    image: str
    usage: Usage
    cache: int
    limit: int | None
    since: float


@dataclass(frozen=True, slots=True)
class Waits:
    """% do último minuto em que algum programa ficou parado esperando."""

    cpu: float = 0.0
    memory: float = 0.0
    disk: float = 0.0


@dataclass(frozen=True, slots=True)
class Snapshot:
    at: float  # relógio monotônico
    total: Usage
    ram_size: int
    received: float = 0.0
    sent: float = 0.0
    waits: Waits | None = None  # None: kernel sem suporte a PSI
    apps: tuple[App, ...] = ()
    containers: tuple[Container, ...] = ()
    docker_problem: str | None = None

    def app(self, key: str) -> App | None:
        return next((a for a in self.apps if a.key == key), None)

    def container(self, id: str) -> Container | None:
        return next((c for c in self.containers if c.id == id), None)
