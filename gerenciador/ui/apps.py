from __future__ import annotations

import time
from collections.abc import Sequence

from gi.repository import Gtk

from .. import identity
from ..model import App, Group, Snapshot
from ..reading import (
    MB, duration, is_cpu_full, is_memory_tight, percent, processes, ram_percent, rate, size,
)
from . import icons
from .widgets import (
    H, V, Action, Cell, Column, DetailPanel, Details, Figure, RankedList, RowData, SortBar, box, figures,
)

_SORTS = {"ram": "Memória", "cpu": "Processador", "disk": "Disco"}
_LINUX_TEXT = {
    identity.DESKTOP.key: "Janelas, menus e barra",
    identity.SOUND.key: "Alto-falantes e microfone",
    identity.SERVICES.key: "Rede, impressão, Bluetooth e outros",
}
_SMOOTH = 5  # amostras na média usada para ordenar


class AppsPage(Gtk.Box):
    def __init__(self, shell):
        super().__init__(orientation=V, spacing=16, css_classes=["page"])
        self._shell = shell
        self._history: Sequence[Snapshot] = ()
        self._sort = "ram"
        self._show_linux = False

        self._cpu = Figure("Processador", meter=True)
        self._ram = Figure("Memória", meter=True)
        self.search = Gtk.SearchEntry(placeholder_text="Buscar aplicativo", width_request=280)
        self.search.connect("search-changed", lambda _e: self._refresh(reorder=True))
        sorting = SortBar(tuple(_SORTS.items()), self._sort_by)
        sorting.set_hexpand(True)
        sorting.set_halign(Gtk.Align.END)

        self._list = RankedList(
            "Nome",
            (Column("Processador", 110, meter=True), Column("Memória", 110, meter=True), Column("Disco", 90)),
            lambda _key: self._show_details(),
            groups=("Aplicativos abertos", "Rodando em segundo plano", "Partes do Linux"),
        )
        self._toggle = Gtk.ToggleButton(css_classes=["flat"])
        self._toggle.connect("toggled", self._toggle_linux)
        self._panel = DetailPanel()

        self.append(figures(self._cpu, self._ram))
        self.append(box(H, 16, self.search, sorting))
        self.append(box(H, 16, box(V, 8, self._list, self._toggle, hexpand=True), self._panel, vexpand=True))

    def update(self, history: Sequence[Snapshot]) -> None:
        self._history = history
        self._refresh()

    def _sort_by(self, id: str) -> None:
        self._sort = id
        self._refresh(reorder=True)

    def _toggle_linux(self, button: Gtk.ToggleButton) -> None:
        self._show_linux = button.get_active()
        self._refresh()

    def _refresh(self, reorder: bool = False) -> None:
        if not self._history:
            return
        now = self._history[-1]
        self._cpu.show_value(
            percent(now.total.cpu), fraction=now.total.cpu / 100, alert=is_cpu_full(self._history)
        )
        self._ram.show_value(
            percent(ram_percent(now)), f"{size(now.total.ram)} de {size(now.ram_size)}",
            ram_percent(now) / 100, is_memory_tight(now),
        )

        linux = [a for a in now.apps if a.group == Group.LINUX]
        self._toggle.set_label(
            f"{'Esconder' if self._show_linux else 'Mostrar'} partes do Linux: "
            f"{percent(sum(a.usage.cpu for a in linux))} do processador, "
            f"{size(sum(a.usage.ram for a in linux))} de memória"
        )
        words = self.search.get_text().strip().casefold()
        shown = [
            a for a in now.apps
            if words in a.name.casefold() and (words or self._show_linux or a.group != Group.LINUX)
        ]
        self._list.show_rows([self._row(a, now) for a in shown], reorder)
        self._show_details()

    def _row(self, app: App, now: Snapshot) -> RowData:
        recent = [a.usage for s in self._history[-_SMOOTH:] if (a := s.app(app.key))]
        return RowData(
            key=app.key,
            title=app.name,
            subtitle=self._subtitle(app, now),
            icon=icons.for_app(app),
            group=app.group,
            rank=sum(getattr(u, self._sort) for u in recent) / len(recent),
            cells=(
                Cell(percent(app.usage.cpu), ((app.usage.cpu / 100, "1"),)),
                Cell(size(app.usage.ram), ((app.usage.ram / now.ram_size, "1"),)),
                Cell(rate(app.usage.disk)),
            ),
        )

    def _subtitle(self, app: App, now: Snapshot) -> str:
        if app.key == identity.DOCKER_KEY:
            count = len(now.containers)
            return "1 container ligado" if count == 1 else f"{count} containers ligados"
        if app.group == Group.LINUX:
            return _LINUX_TEXT.get(app.key, "Controle do computador e memória dividida entre programas")
        return processes(len(app.processes))

    def _show_details(self) -> None:
        now = self._history[-1]
        app = now.app(self._list.selected or "")
        self._panel.set_visible(app is not None)
        if app:
            self._panel.show_details(self._details(app, now))

    def _details(self, app: App, now: Snapshot) -> Details:
        parts = [(p.name, processes(p.count) if p.count else "", size(p.ram)) for p in app.parts]
        if app.usage.swap >= MB:
            parts.append(("No disco (swap)", "", size(app.usage.swap)))
        link, actions = None, ()
        if app.key == identity.DOCKER_KEY:
            link = ("Ver containers", lambda: self._shell.open_tab("containers"))
        elif app.group != Group.LINUX:
            actions = (
                Action(
                    "Fechar aplicativo", f"Fechar {app.name}?", "O que não foi salvo pode ser perdido.",
                    "Fechar", lambda: self._shell.close_app(app),
                ),
                Action(
                    "Forçar encerramento", f"Forçar {app.name} a encerrar?", "O que não foi salvo será perdido.",
                    "Forçar", lambda: self._shell.close_app(app, force=True),
                ),
            )
        technical = []
        if app.processes:
            technical.append(("Processo principal", str(app.processes[0].pid)))
        if app.command:
            technical.append(("Comando", app.command))
        return Details(
            key=app.key,
            title=app.name,
            subtitle=f"Aberto há {duration(time.time() - app.since)}",
            icon=icons.for_app(app),
            parts=tuple(parts),
            technical=tuple(technical),
            actions=actions,
            link=link,
        )
