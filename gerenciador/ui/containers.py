from __future__ import annotations

import time
from collections.abc import Sequence

from gi.repository import Adw, Gtk

from .. import docker
from ..model import Container, Snapshot, Usage
from ..reading import container_total, duration, percent, size
from . import icons
from .widgets import (
    H, V, Action, Cell, Column, DetailPanel, Details, Figure, RankedList, RowData, SortBar, box, figures,
    label,
)

_SORTS = {"total": "Total", "ram": "Memória", "cpu": "Processador"}
_SMOOTH = 5


class ContainersPage(Gtk.Stack):
    def __init__(self, shell):
        super().__init__()
        self._shell = shell
        self._history: Sequence[Snapshot] = ()
        self._sort = "total"

        self._ram = Figure("Na memória", swatch="1")
        self._swap = Figure("No disco (swap)", swatch="2")
        self._problem = label("", "warning", wrap=True)
        self._list = RankedList(
            "Containers ligados",
            (
                Column("Total ocupado", 150, meter=True),
                Column("Na memória", 105, swatch="1"),
                Column("No disco", 95, swatch="2"),
                Column("Processador", 85),
            ),
            lambda _key: self._show_details(),
        )
        self._list.set_hexpand(True)
        self._panel = DetailPanel()
        self.add_named(
            Adw.StatusPage(
                icon_name="package-x-generic-symbolic",
                title="Nenhum container ligado",
            ),
            "empty",
        )
        self.add_named(
            box(
                V, 16, figures(self._ram, self._swap), SortBar(tuple(_SORTS.items()), self._sort_by), self._problem,
                box(H, 16, self._list, self._panel, vexpand=True), css=["page"],
            ),
            "list",
        )

    def update(self, history: Sequence[Snapshot]) -> None:
        self._history = history
        self._refresh()

    def _sort_by(self, id: str) -> None:
        self._sort = id
        self._refresh(reorder=True)

    def _refresh(self, reorder: bool = False) -> None:
        if not self._history:
            return
        now = self._history[-1]
        self.set_visible_child_name("list" if now.containers else "empty")
        if not now.containers:
            return
        used = sum((c.usage for c in now.containers), Usage())
        self._ram.show_value(size(used.ram))
        self._swap.show_value(size(used.swap))
        self._problem.set_visible(now.docker_problem is not None)
        self._problem.set_label(f"{now.docker_problem} Por isso os nomes não aparecem.")
        largest = max(map(container_total, now.containers))
        self._list.show_rows([self._row(c, largest) for c in now.containers], reorder)
        self._show_details()

    def _row(self, c: Container, largest: int) -> RowData:
        recent = [x for s in self._history[-_SMOOTH:] if (x := s.container(c.id))]
        value = container_total if self._sort == "total" else lambda x: getattr(x.usage, self._sort)
        return RowData(
            key=c.id,
            title=c.name,
            subtitle=f"Projeto {c.project}" if c.project else c.image,
            icon=icons.CONTAINER,
            rank=sum(map(value, recent)) / len(recent),
            cells=(
                Cell(size(container_total(c)), ((c.usage.ram / largest, "1"), (c.usage.swap / largest, "2"))),
                Cell(size(c.usage.ram)),
                Cell(size(c.usage.swap) if c.usage.swap else "Nada"),
                Cell(percent(c.usage.cpu)),
            ),
        )

    def _show_details(self) -> None:
        c = self._history[-1].container(self._list.selected or "")
        self._panel.set_visible(c is not None)
        if c:
            self._panel.show_details(self._details(c))

    def _details(self, c: Container) -> Details:
        return Details(
            key=c.id,
            title=c.name,
            subtitle=f"Ligado há {duration(time.time() - c.since)}",
            icon=icons.CONTAINER,
            parts=(
                ("Na memória", "", size(c.usage.ram)),
                ("No disco (swap)", "", size(c.usage.swap) if c.usage.swap else "Nada"),
                ("Cache de arquivos", "", size(c.cache)),
                ("Limite", "", size(c.limit) if c.limit else "Sem limite"),
            ),
            technical=(
                *((("Imagem", c.image),) if c.image else ()),
                ("Logs", f"docker logs -f {c.name}"),
            ),
            actions=(
                Action(
                    "Parar container", f"Parar {c.name}?", "",
                    "Parar", lambda: self._shell.stop_container(c, docker.stop),
                ),
                Action(
                    "Forçar parada", f"Forçar {c.name} a parar?", "Ele para na hora, sem desligar direito.",
                    "Forçar", lambda: self._shell.stop_container(c, docker.kill),
                ),
            ),
        )
