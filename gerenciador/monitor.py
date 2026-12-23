"""Dono único das medições. Cada chamada a sample() devolve uma foto do sistema.

Processador, disco e rede só existem como diferença entre duas leituras. Por isso
um só objeto guarda a leitura anterior, e as telas recebem o resultado pronto.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass

from . import docker, identity, kernel
from .identity import Catalog, Identity
from .kernel import CPUS, HZ, Process
from .model import App, Container, Group, Part, ProcessRef, Snapshot, Usage
from .spending import spent

# Medir memória compartilhada é a leitura mais cara, então cada processo é
# medido de novo só de vez em quando, um punhado por vez.
_SHARED_PER_SAMPLE = 6
_SHARED_FIRST_TIME = 60
_NAMES_EVERY = 30
_MAX_PARTS = 5

_LINUX_KERNEL = Identity("linux:kernel", "Núcleo do Linux e outros", Group.LINUX)
_CHROMIUM_ROLES = {
    "renderer": "Páginas e janelas",
    "gpu-process": "Vídeo e imagem",
    "utility": "Rede, som e outros serviços",
}


@dataclass(frozen=True, slots=True)
class _Reading:
    """Contadores que só fazem sentido comparados com os da leitura seguinte."""

    at: float
    busy: int
    ticks: int
    disk: int
    received: int
    sent: int
    processes: dict[int, Process]
    group_cpu: dict[str, int]
    group_io: dict[str, int]


@dataclass(slots=True)
class _Facts:
    """O que não muda enquanto o processo roda o mesmo programa."""

    comm: str
    executable: str
    role: str
    helper: bool
    command: str


class Monitor:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self._boot = kernel.boot_time()
        self._previous: _Reading | None = None
        self._facts: dict[tuple[int, int], _Facts] = {}
        self._shared: dict[tuple[int, int], tuple[float, float, float]] = {}
        self._names: dict[str, docker.ContainerInfo] = {}
        self._names_age = _NAMES_EVERY
        self._docker_problem: str | None = None

    def sample(self) -> Snapshot:
        now = time.monotonic()
        everything = kernel.processes()
        processes = {pid: p for pid, p in everything.items() if not p.ended}
        self._learn(processes)
        self._measure_shared(processes, now)

        groups: dict[str, kernel.ControlGroup] = {}
        members: dict[str, list[Process]] = defaultdict(list)
        paths: dict[str, str] = {}
        for p in processes.values():
            if id := identity.container_id(p.cgroup):
                members[id].append(p)
                paths[id] = _container_path(p.cgroup, id)
        for id, path in paths.items():
            if group := kernel.control_group(path):
                groups[id] = group

        busy, ticks = kernel.cpu_ticks()
        received, sent = kernel.network_bytes()
        reading = _Reading(
            at=now,
            busy=busy,
            ticks=ticks,
            disk=kernel.disk_bytes(),
            received=received,
            sent=sent,
            processes=everything,
            group_cpu={id: g.cpu_usec for id, g in groups.items()},
            group_io={id: g.io for id, g in groups.items()},
        )
        before = self._previous or reading
        self._previous = reading

        ram_size, ram, swap = kernel.memory()
        elapsed = max(now - before.at, 1e-9)
        total = Usage(
            cpu=_share(busy - before.busy, ticks - before.ticks),
            ram=ram,
            swap=swap,
            disk=(reading.disk - before.disk) / elapsed,
        )
        self._refresh_names(set(groups))
        containers = tuple(
            self._container(id, groups[id], members[id], before, elapsed) for id in groups
        )
        return Snapshot(
            at=now,
            total=total,
            ram_size=ram_size,
            received=(received - before.received) / elapsed,
            sent=(sent - before.sent) / elapsed,
            waits=kernel.waits(),
            apps=self._apps(processes, containers, total, before, reading, elapsed),
            containers=containers,
            docker_problem=self._docker_problem if containers else None,
        )

    def _learn(self, processes: dict[int, Process]) -> None:
        facts = {}
        for p in processes.values():
            key = (p.pid, p.start)
            known = self._facts.get(key)
            if known is None or known.comm != p.comm:
                arguments = kernel.command_line(p.pid)
                known = _Facts(
                    comm=p.comm,
                    executable=kernel.executable(p.pid),
                    role=_role(arguments),
                    helper=any(a.startswith("--type=") for a in arguments),
                    command=" ".join(arguments),
                )
            facts[key] = known
        self._facts = facts

    def _measure_shared(self, processes: dict[int, Process], now: float) -> None:
        keys = {(p.pid, p.start) for p in processes.values()}
        self._shared = {k: v for k, v in self._shared.items() if k in keys}
        new = [k for k in keys if k not in self._shared][:_SHARED_FIRST_TIME]
        oldest = sorted(self._shared, key=lambda k: self._shared[k][2])[:_SHARED_PER_SAMPLE]
        for key in new + oldest:
            ratio = kernel.shared_ratio(key[0])
            # Processo de outro usuário: sem permissão, vale o número cheio.
            self._shared[key] = (*(ratio or (1.0, 1.0)), now if ratio else float("inf"))

    def _usage(self, p: Process, cpu: float, disk: float) -> Usage:
        ram, swap, _ = self._shared.get((p.pid, p.start), (1.0, 1.0, 0))
        return Usage(cpu=cpu, ram=int(p.ram * ram), swap=int(p.swap * swap), disk=disk)

    def _apps(
        self,
        processes: dict[int, Process],
        containers: tuple[Container, ...],
        total: Usage,
        before: _Reading,
        reading: _Reading,
        elapsed: float,
    ) -> tuple[App, ...]:
        who = identity.identify(
            processes, self.catalog, lambda p: self._facts[(p.pid, p.start)].executable
        )
        ticks = reading.ticks - before.ticks
        cpu = spent(before.processes, reading.processes, lambda p: p.cpu_ticks)
        disk = spent(before.processes, reading.processes, lambda p: p.io or 0)
        owned: dict[str, list[tuple[Process, Usage]]] = defaultdict(list)
        named: dict[str, Identity] = {}
        for p in processes.values():
            if identity.container_id(p.cgroup):
                continue
            i = who[p.pid]
            if i.key not in named or i.group < named[i.key].group:
                named[i.key] = i
            usage = self._usage(p, _share(cpu[p.pid], ticks), disk[p.pid] / elapsed)
            owned[i.key].append((p, usage))

        apps = [self._app(named[key], items) for key, items in owned.items()]
        if containers:
            apps = _with_containers(apps, containers)
        rest = total.remainder(sum((a.usage for a in apps), Usage()))
        apps.append(
            App(
                key=_LINUX_KERNEL.key,
                name=_LINUX_KERNEL.name,
                group=_LINUX_KERNEL.group,
                usage=rest,
                parts=_kernel_parts(rest.ram),
                since=self._boot,
            )
        )
        return tuple(apps)

    def _app(self, who: Identity, items: list[tuple[Process, Usage]]) -> App:
        facts = {p.pid: self._facts[(p.pid, p.start)] for p, _ in items}
        root = min((p for p, _ in items), key=lambda p: (facts[p.pid].helper, p.start, p.pid))
        main = facts[root.pid]

        parts: dict[str, list[int]] = defaultdict(list)
        for p, usage in items:
            f = facts[p.pid]
            same_program = f.executable and f.executable == main.executable
            role = f.role or ("Programa principal" if p is root or same_program else p.comm)
            parts[role].append(usage.ram)
        ranked = sorted(
            (Part(name, len(sizes), sum(sizes)) for name, sizes in parts.items()),
            key=lambda part: -part.ram,
        )
        if len(ranked) > _MAX_PARTS:
            rest = ranked[_MAX_PARTS - 1 :]
            ranked = ranked[: _MAX_PARTS - 1] + [
                Part("Outros", sum(r.count for r in rest), sum(r.ram for r in rest))
            ]
        return App(
            key=who.key,
            name=who.name,
            group=who.group,
            usage=sum((u for _, u in items), Usage()),
            parts=tuple(ranked),
            processes=tuple(
                ProcessRef(p.pid, p.start, facts[p.pid].helper)
                for p, _ in sorted(items, key=lambda item: item[0] is not root)
            ),
            since=self._started(root),
            entry_id=who.entry_id,
            command=main.command,
        )

    def _container(
        self,
        id: str,
        group: kernel.ControlGroup,
        members: list[Process],
        before: _Reading,
        elapsed: float,
    ) -> Container:
        info = self._names.get(id) or docker.ContainerInfo(id[:12], "", "")
        cpu_usec = group.cpu_usec - before.group_cpu.get(id, group.cpu_usec)
        return Container(
            id=id,
            name=info.name,
            project=info.project,
            image=info.image,
            usage=Usage(
                cpu=min(100.0, cpu_usec / (elapsed * 1e6 * CPUS) * 100),
                ram=group.ram,
                swap=group.swap,
                disk=max(0, group.io - before.group_io.get(id, group.io)) / elapsed,
            ),
            cache=group.cache,
            limit=group.limit,
            since=self._started(min(members, key=lambda p: p.start)),
        )

    def _refresh_names(self, ids: set[str]) -> None:
        self._names_age += 1
        if not ids or (ids <= self._names.keys() and self._names_age < _NAMES_EVERY):
            return
        self._names_age = 0
        try:
            self._names = docker.running()
            self._docker_problem = None
        except docker.DockerError as error:
            self._docker_problem = str(error)

    def _started(self, p: Process) -> float:
        return self._boot + p.start / HZ


def _share(part: int, whole: int) -> float:
    return min(100.0, max(0.0, part / whole * 100)) if whole > 0 else 0.0


def _kernel_parts(ram: int) -> tuple[Part, ...]:
    known = kernel.kernel_memory()
    shared = min(ram, known["shared"])
    own = min(ram - shared, known["kernel"])
    return (
        Part("Memória dividida entre programas", 0, shared),
        Part("Controle do computador", 0, own),
        Part("Outros", 0, ram - shared - own),
    )


def _container_path(cgroup: str, id: str) -> str:
    """Um contêiner pode ter subgrupos; o que conta é o grupo dele."""
    head, _, _ = cgroup.partition(id)
    return head + id + (".scope" if head.endswith("docker-") else "")


def _role(arguments: list[str]) -> str:
    if "--extension-process" in arguments:
        return "Extensões"
    kind = next((a[7:] for a in arguments if a.startswith("--type=")), None)
    return _CHROMIUM_ROLES.get(kind, "Programa principal") if kind else ""


def _with_containers(apps: list[App], containers: tuple[Container, ...]) -> list[App]:
    usage = sum((c.usage for c in containers), Usage())
    part = Part("Contêineres", len(containers), usage.ram)
    service = next((a for a in apps if a.key == identity.DOCKER_KEY), None)
    docker_app = App(
        key=identity.DOCKER_KEY,
        name=identity.DOCKER.name,
        group=identity.DOCKER.group,
        usage=usage + service.usage if service else usage,
        parts=(part, Part("Serviço do Docker", len(service.processes), service.usage.ram))
        if service
        else (part,),
        since=service.since if service else min(c.since for c in containers),
        command=service.command if service else "",
    )
    return [a for a in apps if a is not service] + [docker_app]
