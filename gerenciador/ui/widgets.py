"""Peças que as abas Aplicativos e Contêineres dividem: faixa, lista e painel."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from gi.repository import Gio, Gtk, Pango

from .drawing import Meter, Swatch

H, V = Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL


def label(text: str = "", *classes: str, wrap: bool = False, **properties) -> Gtk.Label:
    properties.setdefault("xalign", 0)
    if wrap:
        properties.update(wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
    return Gtk.Label(label=text, css_classes=list(classes), **properties)


def box(orientation, spacing: int, *children: Gtk.Widget, css: Sequence[str] = (), **properties) -> Gtk.Box:
    b = Gtk.Box(orientation=orientation, spacing=spacing, css_classes=list(css), **properties)
    for child in children:
        b.append(child)
    return b


class Figure(Gtk.Box):
    """Um número grande com nome, barra opcional e explicação."""

    def __init__(self, title: str, swatch: str | None = None, meter: bool = False):
        super().__init__(orientation=V, spacing=4, width_request=170, valign=Gtk.Align.CENTER)
        head = box(H, 8, label(title, "heading"))
        if swatch:
            head.prepend(Swatch(swatch))
        self._value = label("", "title-2")
        self._note = label("", "dim-label")
        self._meter = Meter(8) if meter else None
        for child in (head, self._value, self._meter, self._note):
            if child:
                self.append(child)

    def show_value(self, value: str, note: str, fraction: float = 0.0, alert: bool = False) -> None:
        self._value.set_label(value)
        self._note.set_label(note)
        if self._meter:
            self._meter.set_parts((fraction, "alert" if alert else "1"))


class Banner(Gtk.Box):
    """A frase que resume a tela."""

    def __init__(self, *figures: Figure, link: tuple[str, Callable[[], None]] | None = None):
        super().__init__(orientation=H, spacing=16, css_classes=["card", "panel"])
        self._icon = Gtk.Image(pixel_size=28, valign=Gtk.Align.START, css_classes=["tile"])
        self._title = label("", "title-2", wrap=True)
        self._text = label("", "dim-label", wrap=True)
        text = box(V, 4, self._title, self._text, hexpand=True, valign=Gtk.Align.CENTER)
        if link:
            button = Gtk.Button(label=link[0], halign=Gtk.Align.START, css_classes=["flat", "accent", "link-button"])
            button.connect("clicked", lambda _b: link[1]())
            text.append(button)
        self.append(self._icon)
        self.append(text)
        self.append(box(H, 28, *figures))

    def show_text(self, title: str, text: str, icon: str, alert: bool = False) -> None:
        self._title.set_label(title)
        self._text.set_label(text)
        self._icon.set_from_icon_name(icon)
        self._icon.set_css_classes(["tile", "alert"] if alert else ["tile"])


class SortBar(Gtk.Box):
    def __init__(self, options: Sequence[tuple[str, str]], on_change: Callable[[str], None]):
        super().__init__(spacing=12, valign=Gtk.Align.CENTER)
        self.append(label("Mostrar primeiro quem usa mais", "dim-label"))
        buttons = box(H, 0, css=["linked"])
        first = None
        for id, title in options:
            button = Gtk.ToggleButton(label=title, group=first)
            first = first or button
            button.connect("toggled", lambda b, id=id: on_change(id) if b.get_active() else None)
            buttons.append(button)
        first.set_active(True)
        self.append(buttons)


@dataclass(frozen=True, slots=True)
class Column:
    title: str
    width: int
    swatch: str | None = None
    meter: bool = False


@dataclass(frozen=True, slots=True)
class Cell:
    text: str
    parts: tuple[tuple[float, str], ...] = ()


@dataclass(frozen=True, slots=True)
class RowData:
    key: str
    title: str
    subtitle: str
    icon: Gio.Icon
    cells: tuple[Cell, ...]
    rank: float  # maior aparece antes
    group: int = 0
    badge: str = ""


class _Row(Gtk.ListBoxRow):
    def __init__(self, columns: Sequence[Column]):
        super().__init__()
        self.group = 0
        self.position = 0
        self._icon = Gtk.Image(pixel_size=32)
        self._title = label("", "heading", ellipsize=Pango.EllipsizeMode.END)
        self._badge = label("", "badge", visible=False)
        self._subtitle = label("", "dim-label", "caption", ellipsize=Pango.EllipsizeMode.END)
        line = box(H, 8, self._title, self._badge)
        content = box(H, 14, self._icon, box(V, 2, line, self._subtitle, hexpand=True, valign=Gtk.Align.CENTER), css=["row-content"])
        self._cells: list[tuple[Gtk.Label, Meter | None]] = []
        for column in columns:
            text = label("", "numeric")
            meter = Meter(5, track=column.swatch is None and column.width < 150) if column.meter else None
            cell = box(V, 5, text, width_request=column.width, valign=Gtk.Align.CENTER)
            if meter:
                cell.append(meter)
            self._cells.append((text, meter))
            content.append(cell)
        self.set_child(content)

    def show_data(self, data: RowData) -> None:
        self.group = data.group
        self._icon.set_from_gicon(data.icon)
        self._title.set_label(data.title)
        self._subtitle.set_label(data.subtitle)
        self._badge.set_label(data.badge)
        self._badge.set_visible(bool(data.badge))
        for (text, meter), cell in zip(self._cells, data.cells):
            text.set_label(cell.text)
            if meter:
                meter.set_parts(*cell.parts)


def _compare(a: _Row, b: _Row) -> int:
    left, right = (a.group, a.position), (b.group, b.position)
    return (left > right) - (left < right)


class RankedList(Gtk.Box):
    """Lista ordenada por uso que não pula enquanto o mouse está em cima."""

    def __init__(self, title: str, columns: Sequence[Column], on_select: Callable[[str], None], groups: Sequence[str] = ()):
        super().__init__(orientation=V, css_classes=["card"], vexpand=True, overflow=Gtk.Overflow.HIDDEN)
        self._columns, self._groups, self._on_select = columns, groups, on_select
        self._rows: dict[str, _Row] = {}
        self._hovering = False

        header = box(H, 14, label(title, "heading", hexpand=True), css=["list-header"])
        for column in columns:
            head = box(H, 8, label(column.title, "dim-label", "caption-heading"), width_request=column.width)
            if column.swatch:
                head.prepend(Swatch(column.swatch))
            header.append(head)

        self._list = Gtk.ListBox(css_classes=["ranked"], selection_mode=Gtk.SelectionMode.BROWSE)
        self._list.set_sort_func(_compare)
        self._list.set_header_func(self._header)
        self._list.connect("row-selected", self._selected)
        self._list.set_placeholder(label("Nada com esse nome está em execução.", "dim-label", "empty", xalign=0.5))
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: self._hover(True))
        motion.connect("leave", lambda *_: self._hover(False))
        self._list.add_controller(motion)

        self.append(header)
        self.append(Gtk.ScrolledWindow(child=self._list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))

    @property
    def selected(self) -> str | None:
        row = self._list.get_selected_row()
        return next((k for k, r in self._rows.items() if r is row), None)

    def select(self, key: str) -> None:
        if key in self._rows:
            self._list.select_row(self._rows[key])

    def show_rows(self, data: Sequence[RowData], reorder: bool = False) -> None:
        wanted = {d.key for d in data}
        lost_selection = self.selected not in wanted
        for key in self._rows.keys() - wanted:
            self._list.remove(self._rows.pop(key))
        ranked = sorted(data, key=lambda d: (d.group, -d.rank, d.title))
        for position, item in enumerate(ranked):
            row = self._rows.get(item.key)
            is_new = row is None
            if row is None:
                row = self._rows[item.key] = _Row(self._columns)
            if is_new or reorder or not self._hovering:
                row.position = position
            row.show_data(item)
            if is_new:
                self._list.append(row)
        self._list.invalidate_sort()
        self._list.invalidate_headers()
        if lost_selection and ranked:
            self.select(ranked[0].key)

    def _hover(self, inside: bool) -> None:
        self._hovering = inside

    def _selected(self, _list, row: _Row | None) -> None:
        if row is not None and (key := self.selected):
            self._on_select(key)

    def _header(self, row: _Row, before: _Row | None) -> None:
        if not self._groups or (before and before.group == row.group):
            row.set_header(None)
        elif row.get_header() is None or row.get_header().get_label() != self._groups[row.group]:
            row.set_header(label(self._groups[row.group], "dim-label", "caption-heading", "group-title"))


@dataclass(frozen=True, slots=True)
class Action:
    label: str
    title: str
    text: str
    confirm: str
    run: Callable[[], None]


@dataclass(frozen=True, slots=True)
class Details:
    key: str
    title: str
    subtitle: str
    icon: Gio.Icon
    text: str
    parts: tuple[tuple[str, str, str], ...]  # nome, explicação, valor
    note: str = ""
    technical: tuple[tuple[str, str], ...] = ()
    actions: tuple[Action, ...] = ()
    link: tuple[str, Callable[[], None]] | None = None


class DetailPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=V, css_classes=["card"], width_request=340, overflow=Gtk.Overflow.HIDDEN)
        # Sem isto o painel herda o hexpand dos filhos e rouba espaço da lista.
        self.set_hexpand(False)
        self._details: Details | None = None
        self._pending: int | None = None  # ação esperando confirmação

        self._icon = Gtk.Image(pixel_size=48)
        self._title = label("", "title-3", wrap=True)
        self._subtitle = label("", "dim-label")
        self._text = label("", wrap=True)
        self._parts = box(V, 0)
        self._part_rows: list[tuple[Gtk.Label, Gtk.Label, Gtk.Label]] = []
        self._note = label("", wrap=True)
        self._link = Gtk.Button(halign=Gtk.Align.START, css_classes=["flat", "accent", "link-button"])
        self._link.connect("clicked", lambda _b: self._details.link[1]())
        self._technical = label("", "caption", wrap=True, selectable=True)
        technical = Gtk.Expander(label="Detalhes técnicos", child=self._technical)

        self._buttons = box(V, 8)
        self._confirm_title = label("", "heading", wrap=True)
        self._confirm_text = label("", wrap=True)
        self._confirm_button = Gtk.Button(css_classes=["destructive-action"], hexpand=True)
        self._confirm_button.connect("clicked", self._run)
        cancel = Gtk.Button(label="Cancelar", hexpand=True)
        cancel.connect("clicked", lambda _b: self._ask(None))
        self._confirm = box(
            V, 10, self._confirm_title, self._confirm_text,
            box(H, 8, self._confirm_button, cancel, homogeneous=True),
            css=["confirm"], visible=False,
        )

        content = box(
            V, 16,
            box(H, 14, self._icon, box(V, 2, self._title, self._subtitle, valign=Gtk.Align.CENTER)),
            self._text,
            box(V, 4, label("Para onde vai a memória", "heading"), self._parts),
            self._note, self._link, self._buttons, self._confirm, technical,
            css=["panel"],
        )
        self.append(Gtk.ScrolledWindow(child=content, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))

    def show_details(self, details: Details) -> None:
        before, self._details = self._details, details
        self._icon.set_from_gicon(details.icon)
        self._title.set_label(details.title)
        self._subtitle.set_label(details.subtitle)
        for widget, text in ((self._text, details.text), (self._note, details.note)):
            widget.set_label(text)
            widget.set_visible(bool(text))
        self._show_parts(details.parts)
        self._link.set_visible(details.link is not None)
        if details.link:
            self._link.set_label(details.link[0])
        technical = "\n".join(f"{name}: {value}" for name, value in details.technical)
        # Trocar o texto desfaz a seleção de quem está copiando o comando.
        if technical != self._technical.get_label():
            self._technical.set_label(technical)

        labels = [a.label for a in details.actions]
        if before is None or before.key != details.key or [a.label for a in before.actions] != labels:
            self._show_buttons(labels)
            self._ask(None)
        elif self._pending is not None:
            self._ask(self._pending)

    def _show_parts(self, parts) -> None:
        while len(self._part_rows) > len(parts):
            self._parts.remove(self._parts.get_last_child())
            self._part_rows.pop()
        while len(self._part_rows) < len(parts):
            row = (label("", wrap=True), label("", "dim-label", "caption", wrap=True), label("", "numeric", "heading"))
            self._part_rows.append(row)
            self._parts.append(box(H, 12, box(V, 2, row[0], row[1], hexpand=True), row[2], css=["part"]))
        for row, (name, note, value) in zip(self._part_rows, parts):
            for widget, text in zip(row, (name, note, value)):
                widget.set_label(text)
            row[1].set_visible(bool(note))

    def _show_buttons(self, labels: list[str]) -> None:
        while child := self._buttons.get_first_child():
            self._buttons.remove(child)
        for index, text in enumerate(labels):
            button = Gtk.Button(label=text, css_classes=["suggested-action"] if index == 0 else [])
            button.connect("clicked", lambda _b, i=index: self._ask(i))
            self._buttons.append(button)

    def _ask(self, index: int | None) -> None:
        self._pending = index
        self._confirm.set_visible(index is not None)
        self._buttons.set_visible(index is None and bool(self._details.actions))
        if index is not None:
            action = self._details.actions[index]
            self._confirm_title.set_label(action.title)
            self._confirm_text.set_label(action.text)
            self._confirm_button.set_label(action.confirm)

    def _run(self, _button) -> None:
        action = self._details.actions[self._pending]
        self._ask(None)
        action.run()
