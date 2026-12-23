"""Quanto cada processo gastou entre duas leituras, contando os filhos que já terminaram.

Compilar um projeto cria milhares de processos que vivem milissegundos: nascem e
morrem entre duas leituras, e nenhuma lista os mostra. Quando um processo termina,
o Linux passa os contadores dele para o pai. É por ali que o gasto aparece.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping

from .kernel import Process


def spent(
    before: Mapping[int, Process], now: Mapping[int, Process], counter: Callable[[Process], int]
) -> dict[int, int]:
    """O contador precisa incluir o que veio dos filhos encerrados."""

    def gone(pid: int) -> bool:
        return pid not in now or now[pid].start != before[pid].start

    # O que o filho já tinha gastado na leitura anterior foi contado naquela vez.
    # O pai recebe o total dele, então essa parte sai da conta do pai.
    counted: dict[int, int] = defaultdict(int)
    for pid, p in before.items():
        if not gone(pid):
            continue
        heir, seen = p.ppid, {pid}
        while heir in before and heir not in seen and gone(heir):
            seen.add(heir)
            heir = before[heir].ppid
        counted[heir] += counter(p)

    result = {}
    for pid, p in now.items():
        start = counter(before[pid]) if pid in before and not gone(pid) else 0
        result[pid] = max(0, counter(p) - start - counted[pid])
    return result
