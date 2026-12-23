from __future__ import annotations

from collections.abc import Sequence

from gi.repository import Gtk, Pango

from ..model import Snapshot
from ..reading import OTHERS as OTHERS_KEY
from ..reading import Change, Resource, Series, View, changes, percent, view
from .drawing import OTHERS, SLOTS, Chart, Mark, Meter, Spark, Swatch
from .widgets import H, V, box, label

_MAX_ROWS = len(SLOTS) + 1


class ColorBook:
    """Cada aplicativo fica com a mesma cor enquanto estiver no gráfico."""

    def __init__(self):
        self._slots: dict[Resource, dict[str, str]] = {}

    def assign(self, resource: Resource, series: Sequence[Series]) -> dict[str, str]:
        keys = [s.key for s in series if s.key != OTHERS_KEY]
        kept = {k: v for k, v in self._slots.get(resource, {}).items() if k in keys}
        free = iter([slot for slot in SLOTS if slot not in kept.values()])
        for key in keys:
            if key not in kept:
                kept[key] = next(free)
        self._slots[resource] = kept
        return {**kept, OTHERS_KEY: OTHERS}


class _ResourceRow(Gtk.ListBoxRow):
    def __init__(self, resource: Resource):
        super().__init__()
        self.resource = resource
        self._value = label("", "numeric")
        self._status = label("", "dim-label", "caption")
        self._spark = Spark()
        text = box(V, 2, label(resource.value, "heading"), self._value, self._status, hexpand=True)
        self.set_child(box(H, 12, text, self._spark, css=["row-content"]))

    def show_view(self, v: View) -> None:
        self._value.set_label(v.value)
        self._status.set_label(v.status)
        self._spark.show_view(v)


class _ChangeRow(Gtk.ListBoxRow):
    def __init__(self, change: Change):
        super().__init__()
        self._when = label("", "dim-label", "caption")
        self._what = label("", wrap=True, max_width_chars=26)
        self.set_child(box(V, 2, self._when, self._what, css=["row-content"]))
        self.show_change(change)

    def show_change(self, change: Change) -> None:
        self.change = change
        self._when.set_label("agora" if change.ago == 0 else f"há {change.ago} segundos")
        self._what.set_label(f"{change.who} {change.what}")


class _WaitRow(Gtk.Box):
    def __init__(self, title: str):
        super().__init__(orientation=V, spacing=6)
        self._value = label("", "heading", "numeric", hexpand=True, xalign=1)
        self._meter = Meter(8)
        self.append(box(H, 12, label(title), self._value))
        self.append(self._meter)

    def show_wait(self, value: float) -> None:
        self._value.set_label("Sem espera" if value < 0.5 else f"{percent(value)} do tempo")
        self._meter.set_parts((value / 100 if value >= 0.5 else 0, "alert" if value >= 10 else "1"))


class PerformancePage(Gtk.ScrolledWindow):
    def __init__(self):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self._history: Sequence[Snapshot] = ()
        self._resource = Resource.MEMORY
        self._colors = ColorBook()

        self._resources = Gtk.ListBox(css_classes=["card", "ranked"], selection_mode=Gtk.SelectionMode.BROWSE)
        self._resource_rows = [_ResourceRow(r) for r in Resource]
        for row in self._resource_rows:
            self._resources.append(row)
        self._resources.connect("row-selected", self._pick)

        self._changes = Gtk.ListBox(css_classes=["ranked"], selection_mode=Gtk.SelectionMode.NONE)
        self._changes.set_placeholder(label("Nada de diferente por aqui.", "dim-label", "empty"))
        self._changes.connect("row-activated", lambda _l, row: self._open(row.change.resource))
        news_title = label("O que mudou no último minuto", "heading", "list-header", wrap=True)
        side = box(
            V, 16, self._resources, box(V, 0, news_title, self._changes, css=["card"]), width_request=270
        )

        self._title = label("", "title-2", wrap=True)
        self._text = label("", "dim-label", wrap=True)
        self._value = label("", "title-1", "numeric", xalign=1)
        self._subtitle = label("", "dim-label", xalign=1)
        self._chart = Chart()
        chart = box(
            V, 16,
            box(H, 24, box(V, 4, self._title, self._text, hexpand=True), box(V, 0, self._value, self._subtitle)),
            self._chart, css=["card", "panel"],
        )

        self._table_title = label("", "heading", hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        self._table = Gtk.Grid(column_spacing=16, row_spacing=12)
        self._table.attach(self._table_title, 0, 0, 2, 1)
        for column, text in ((2, "Agora"), (3, "Maior no minuto")):
            self._table.attach(label(text, "dim-label", "caption-heading", xalign=1), column, 0, 1, 1)
        self._table_rows = [self._table_row(i + 1) for i in range(_MAX_ROWS)]
        self._total = self._table_row(_MAX_ROWS + 1, total=True)

        self._waits = {
            "memory": _WaitRow("Memória"), "disk": _WaitRow("Disco"), "cpu": _WaitRow("Processador")
        }
        explanation = label(
            "Quanto do último minuto algum programa ficou parado, esperando:", "dim-label", "caption",
            wrap=True, max_width_chars=36,
        )
        self._wait_card = box(
            V, 14, box(V, 4, label("O que está deixando lento", "heading"), explanation),
            *self._waits.values(), css=["card", "panel"], width_request=300, hexpand=False,
        )
        table_card = box(V, 0, self._table, css=["card", "panel"], hexpand=True)
        main = box(V, 16, chart, box(H, 16, table_card, self._wait_card), hexpand=True)
        self.set_child(box(H, 16, side, main, css=["page"]))

    def _table_row(self, line: int, total: bool = False):
        swatch = Swatch()
        name = label("Total" if total else "", hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        now, peak = label("", "numeric", "heading", xalign=1), label("", "numeric", xalign=1)
        if total:
            name.add_css_class("heading")
            self._table.attach(name, 0, line, 2, 1)
        else:
            self._table.attach(swatch, 0, line, 1, 1)
            self._table.attach(name, 1, line, 1, 1)
        self._table.attach(now, 2, line, 1, 1)
        self._table.attach(peak, 3, line, 1, 1)
        return swatch, name, now, peak

    def update(self, history: Sequence[Snapshot]) -> None:
        self._history = history
        for row in self._resource_rows:
            row.show_view(view(history, row.resource))
        if self._resources.get_selected_row() is None:
            self._open(self._resource)
        self._refresh()

    def _open(self, resource: Resource) -> None:
        self._resources.select_row(next(r for r in self._resource_rows if r.resource is resource))

    def _pick(self, _list, row: _ResourceRow | None) -> None:
        if row and row.resource is not self._resource:
            self._resource = row.resource
            self._refresh()

    def _refresh(self) -> None:
        v = view(self._history, self._resource)
        colors = self._colors.assign(self._resource, v.series)
        self._title.set_label(v.title)
        self._text.set_label(v.text)
        self._value.set_label(v.value)
        self._subtitle.set_label(v.subtitle)

        news = changes(self._history)
        related = next((c for c in news if c.resource is self._resource and c.ago > 0), None)
        self._chart.show_view(v, colors, related and Mark(related.ago, related.who))
        self._show_changes(news)

        self._table_title.set_label(v.table_title)
        for i, widgets in enumerate(self._table_rows):
            series = v.series[i] if i < len(v.series) else None
            for widget in widgets:
                widget.set_visible(series is not None)
            if series:
                swatch, name, now, peak = widgets
                swatch.set_color(colors[series.key])
                name.set_label(series.name)
                now.set_label(v.format(series.values[-1]))
                peak.set_label(v.format(max(series.values)))
        self._total[2].set_label(v.format(v.totals[-1]))
        self._total[3].set_label(v.format(max(v.totals)))

        waits = self._history[-1].waits
        self._wait_card.set_visible(waits is not None)
        if waits:
            for name, row in self._waits.items():
                row.show_wait(getattr(waits, name))

    def _show_changes(self, news: Sequence[Change]) -> None:
        rows = []
        while row := self._changes.get_row_at_index(len(rows)):
            rows.append(row)
        for row, change in zip(rows, news):
            row.show_change(change)
        for change in news[len(rows):]:
            self._changes.append(_ChangeRow(change))
        for row in rows[len(news):]:
            self._changes.remove(row)
