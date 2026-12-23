"""Encerrar programas. Confere a identidade antes, porque o Linux reaproveita pids."""

from __future__ import annotations

import os
import signal
from collections.abc import Iterable

from . import kernel
from .model import App, ProcessRef


def close(app: App) -> int:
    """Pede para encerrar. Devolve quantos processos recusaram por permissão.

    Os auxiliares (abas, por exemplo) ficam de fora: o principal encerra cada um
    na ordem certa e consegue salvar a sessão.
    """
    main = [p for p in app.processes if not p.helper]
    return _signal(main or app.processes, signal.SIGTERM)


def kill(app: App) -> int:
    return _signal(app.processes, signal.SIGKILL)


def alive(processes: Iterable[ProcessRef]) -> bool:
    return any(kernel.start_of(p.pid) == p.start for p in processes)


def _signal(processes: Iterable[ProcessRef], number: signal.Signals) -> int:
    refused = 0
    for p in processes:
        try:
            handle = os.pidfd_open(p.pid)
        except OSError:
            continue
        try:
            if kernel.start_of(p.pid) == p.start:
                signal.pidfd_send_signal(handle, number)
        except ProcessLookupError:
            pass
        except PermissionError:
            refused += 1
        finally:
            os.close(handle)
    return refused
