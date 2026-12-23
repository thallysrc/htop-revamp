"""Leitura crua de /proc e /sys. Não guarda estado nem interpreta nada."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .model import Waits

PROC = Path("/proc")
CGROUP = Path("/sys/fs/cgroup")
HZ = os.sysconf("SC_CLK_TCK")
CPUS = os.cpu_count() or 1

_KERNEL_THREAD = 0x00200000
_SECTOR = 512
# Roda centenas de vezes por amostra: procurar só estas linhas custa bem menos
# do que interpretar o arquivo inteiro.
_STATUS = re.compile(r"^(Uid|RssAnon|VmSwap):\s+(\d+)", re.MULTILINE)
_IO = re.compile(r"^(?:read|write)_bytes: (\d+)", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Process:
    pid: int
    ppid: int
    start: int  # em ticks desde que o computador ligou
    comm: str
    uid: int
    cpu_ticks: int  # com os filhos que já terminaram, como em io
    ram: int
    swap: int
    io: int | None  # None: processo de outro usuário
    cgroup: str
    ended: bool = False  # terminou, mas o pai ainda não recebeu os contadores


def _read(path: Path | str) -> str:
    with open(path, "rb") as f:
        return f.read().decode("utf-8", "replace")


def _fields(text: str) -> dict[str, int]:
    """Lê 'Nome:  123 kB' e 'nome 123'; valores em kB viram bytes."""
    out = {}
    for line in text.splitlines():
        name, _, rest = line.replace(":", " ", 1).partition(" ")
        value = rest.split()
        if value and value[0].isdigit():
            out[name] = int(value[0]) * (1024 if value[-1] == "kB" else 1)
    return out


def parse_stat(text: str) -> tuple[str, list[str]]:
    # O nome pode conter espaços e parênteses; o último ')' é o que fecha.
    head, _, tail = text.rpartition(")")
    return head.partition("(")[2], tail.split()


def process(pid: int) -> Process | None:
    """None para threads do kernel e processos que sumiram."""
    base = f"{PROC}/{pid}"
    try:
        comm, stat = parse_stat(_read(f"{base}/stat"))
        if int(stat[6]) & _KERNEL_THREAD:
            return None
        status = dict(_STATUS.findall(_read(f"{base}/status")))
        cgroup = _read(f"{base}/cgroup")
    except (OSError, IndexError):
        return None
    try:
        io = sum(map(int, _IO.findall(_read(f"{base}/io"))))
    except OSError:
        io = None
    unified = next((l[3:] for l in cgroup.splitlines() if l.startswith("0::")), "")
    return Process(
        pid=pid,
        ppid=int(stat[1]),
        start=int(stat[19]),
        comm=comm,
        uid=int(status.get("Uid", 0)),
        cpu_ticks=sum(map(int, stat[11:15])),
        ram=int(status.get("RssAnon", 0)) * 1024,
        swap=int(status.get("VmSwap", 0)) * 1024,
        io=io,
        cgroup=unified,
        ended=stat[0] == "Z",
    )


def processes() -> dict[int, Process]:
    found = (process(int(name)) for name in os.listdir(PROC) if name.isdigit())
    return {p.pid: p for p in found if p}


def start_of(pid: int) -> int | None:
    try:
        return int(parse_stat(_read(f"{PROC}/{pid}/stat"))[1][19])
    except (OSError, IndexError):
        return None


def executable(pid: int) -> str:
    try:
        return os.readlink(f"{PROC}/{pid}/exe").removesuffix(" (deleted)")
    except OSError:
        return ""


def command_line(pid: int) -> list[str]:
    try:
        text = _read(f"{PROC}/{pid}/cmdline")
    except OSError:
        return []
    # Programas como o Chrome reescrevem a linha inteira com espaços no lugar de \0.
    parts = [a for a in text.split("\0") if a]
    return parts[0].split(" ") if len(parts) == 1 else parts


def shared_ratio(pid: int) -> tuple[float, float] | None:
    """Fração da memória e do swap que é mesmo do processo.

    Processos criados por fork dividem páginas. Somar o valor cheio de cada um
    contaria a mesma memória várias vezes.
    """
    try:
        rollup = _fields(_read(f"{PROC}/{pid}/smaps_rollup"))
    except OSError:
        return None
    anon, swap = rollup.get("Anonymous", 0), rollup.get("Swap", 0)
    return (
        rollup.get("Pss_Anon", anon) / anon if anon else 1.0,
        rollup.get("SwapPss", swap) / swap if swap else 1.0,
    )


def kernel_memory() -> dict[str, int]:
    info = _fields(_read(PROC / "meminfo"))
    return {
        "shared": info.get("Shmem", 0),
        "kernel": sum(info.get(k, 0) for k in ("SUnreclaim", "KernelStack", "PageTables")),
    }


def boot_time() -> float:
    return float(_fields(_read(PROC / "stat")).get("btime", 0))


def cpu_ticks() -> tuple[int, int]:
    """(ocupado, total) somando todos os núcleos."""
    values = [int(v) for v in _read(PROC / "stat").split("\n", 1)[0].split()[1:9]]
    total = sum(values)
    return total - values[3] - values[4], total


def memory() -> tuple[int, int, int]:
    """(tamanho, em uso, swap em uso)."""
    info = _fields(_read(PROC / "meminfo"))
    return (
        info["MemTotal"],
        info["MemTotal"] - info["MemAvailable"],
        info["SwapTotal"] - info["SwapFree"],
    )


def disk_bytes() -> int:
    """Só discos físicos: partições e volumes contariam o mesmo dado de novo."""
    total = 0
    for line in _read(PROC / "diskstats").splitlines():
        f = line.split()
        if os.path.exists(f"/sys/block/{f[2]}/device"):
            total += (int(f[5]) + int(f[9])) * _SECTOR
    return total


def network_bytes() -> tuple[int, int]:
    """(recebidos, enviados) nas placas físicas, sem as redes virtuais do Docker."""
    received = sent = 0
    for line in _read(PROC / "net/dev").splitlines()[2:]:
        name, _, rest = line.partition(":")
        if os.path.exists(f"/sys/class/net/{name.strip()}/device"):
            f = rest.split()
            received += int(f[0])
            sent += int(f[8])
    return received, sent


def waits() -> Waits | None:
    def last_minute(resource: str) -> float:
        match = re.search(r"some .*?avg60=([\d.]+)", _read(PROC / "pressure" / resource))
        return float(match[1]) if match else 0.0

    try:
        return Waits(last_minute("cpu"), last_minute("memory"), last_minute("io"))
    except OSError:
        return None


@dataclass(frozen=True, slots=True)
class ControlGroup:
    ram: int
    swap: int
    cache: int
    limit: int | None
    cpu_usec: int
    io: int


def control_group(path: str) -> ControlGroup | None:
    base = CGROUP / path.lstrip("/")
    try:
        stat = _fields(_read(base / "memory.stat"))
        current = int(_read(base / "memory.current"))
        limit = _read(base / "memory.max").strip()
        cpu = _fields(_read(base / "cpu.stat"))["usage_usec"]
    except (OSError, KeyError, ValueError):
        return None
    cache = stat.get("file", 0) - stat.get("shmem", 0)
    return ControlGroup(
        ram=max(0, current - cache),
        swap=_optional_int(base / "memory.swap.current"),
        cache=cache,
        limit=None if limit == "max" else int(limit),
        cpu_usec=cpu,
        io=_group_io(base),
    )


def _optional_int(path: Path) -> int:
    try:
        return int(_read(path))
    except (OSError, ValueError):
        return 0


def _group_io(base: Path) -> int:
    try:
        lines = _read(base / "io.stat").splitlines()
    except OSError:
        return 0
    total = 0
    for line in lines:
        device, _, rest = line.partition(" ")
        if os.path.exists(f"/sys/dev/block/{device}/device"):
            total += sum(int(v) for v in re.findall(r"[rw]bytes=(\d+)", rest))
    return total
