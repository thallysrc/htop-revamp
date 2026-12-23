"""Desenhos próprios: barra de uso, minigráfico e gráfico de áreas."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from gi.repository import Adw, Gdk, Graphene, Gsk, Gtk

from ..reading import WINDOW, View, tick_label

# Validadas para daltonismo e contraste em cada fundo; a ordem faz parte disso.
_COLORS = {
    "light": {"1": "#257de0", "2": "#f2a600", "3": "#00b894", "others": "#8a94a3", "alert": "#f2a600"},
    "dark": {"1": "#338ced", "2": "#d28e05", "3": "#00a888", "others": "#8a94a3", "alert": "#d28e05"},
}
SLOTS = ("1", "2", "3")
OTHERS = "others"


def color(name: str, alpha: float = 1.0) -> Gdk.RGBA:
    theme = "dark" if Adw.StyleManager.get_default().get_dark() else "light"
    rgba = Gdk.RGBA()
    rgba.parse(_COLORS[theme][name])
    rgba.alpha = alpha
    return rgba


def _rect(x: float, y: float, width: float, height: float) -> Graphene.Rect:
    return Graphene.Rect().init(x, y, width, height)


def _pill(snapshot: Gtk.Snapshot, x: float, y: float, width: float, height: float, rgba, radius=None) -> None:
    rect = _rect(x, y, width, height)
    outline = Gsk.RoundedRect()
    outline.init_from_rect(rect, height / 2 if radius is None else radius)
    snapshot.push_rounded_clip(outline)
    snapshot.append_color(rgba, rect)
    snapshot.pop()


def _polyline(points: Sequence[tuple[float, float]], close: bool = False) -> Gsk.Path:
    builder = Gsk.PathBuilder.new()
    builder.move_to(*points[0])
    for point in points[1:]:
        builder.line_to(*point)
    if close:
        builder.close()
    return builder.to_path()


def _line() -> Gsk.Stroke:
    stroke = Gsk.Stroke.new(2)
    stroke.set_line_join(Gsk.LineJoin.ROUND)
    stroke.set_line_cap(Gsk.LineCap.ROUND)
    return stroke


class _Drawing(Gtk.Widget):
    def __init__(self, **properties):
        super().__init__(**properties)
        # O gerenciador de tema vive mais que o desenho: sem desligar, vazaria.
        manager = Adw.StyleManager.get_default()
        self._theme = None
        self.connect("realize", lambda *_: self._follow(manager))
        self.connect("unrealize", lambda *_: self._unfollow(manager))

    def _follow(self, manager) -> None:
        self._theme = manager.connect("notify::dark", lambda *_: self.queue_draw())

    def _unfollow(self, manager) -> None:
        manager.disconnect(self._theme)


class Meter(_Drawing):
    """Barra de uso. Aceita partes, como memória e disco lado a lado."""

    __gtype_name__ = "GerenciadorMeter"
    GAP = 2

    def __init__(self, height: int = 5, track: bool = True):
        super().__init__(accessible_role=Gtk.AccessibleRole.PRESENTATION, valign=Gtk.Align.CENTER)
        self._height, self._track = height, track
        self._parts: tuple[tuple[float, str], ...] = ()

    def set_parts(self, *parts: tuple[float, str]) -> None:
        if parts != self._parts:
            self._parts = parts
            self.queue_draw()

    def do_measure(self, orientation, _for_size):
        size = self._height if orientation == Gtk.Orientation.VERTICAL else 24
        return size, size, -1, -1

    def do_snapshot(self, snapshot):
        width, height = self.get_width(), self.get_height()
        if self._track:
            main = self._parts[0][1] if self._parts else "1"
            _pill(snapshot, 0, 0, width, height, color(main, 0.18))
        x = 0.0
        for fraction, name in self._parts:
            if fraction <= 0:
                continue
            length = min(width - x, max(2.0, fraction * width))
            if length > 0:
                _pill(snapshot, x, 0, length, height, color(name), min(height, length) / 2)
            x += length + self.GAP


class Swatch(_Drawing):
    __gtype_name__ = "GerenciadorSwatch"

    def __init__(self, name: str = OTHERS):
        super().__init__(
            accessible_role=Gtk.AccessibleRole.PRESENTATION,
            valign=Gtk.Align.CENTER,
            halign=Gtk.Align.CENTER,
        )
        self._name = name

    def set_color(self, name: str) -> None:
        if name != self._name:
            self._name = name
            self.queue_draw()

    def do_measure(self, _orientation, _for_size):
        return 12, 12, -1, -1

    def do_snapshot(self, snapshot):
        _pill(snapshot, 0, 0, 12, 12, color(self._name), 4)


class Spark(_Drawing):
    __gtype_name__ = "GerenciadorSpark"

    def __init__(self):
        super().__init__(accessible_role=Gtk.AccessibleRole.PRESENTATION, valign=Gtk.Align.CENTER)
        self._view: View | None = None

    def show_view(self, view: View) -> None:
        self._view = view
        self.queue_draw()

    def do_measure(self, orientation, _for_size):
        size = 36 if orientation == Gtk.Orientation.VERTICAL else 84
        return size, size, -1, -1

    def do_snapshot(self, snapshot):
        width, height = self.get_width(), self.get_height()
        base = self.get_color()
        base.alpha = 0.2
        snapshot.append_color(base, _rect(0, height - 1, width, 1))
        if not self._view:
            return
        points = [
            (width * (1 - ago / WINDOW), (height - 3) * (1 - value / self._view.top) + 1)
            for ago, value in zip(self._view.times, self._view.totals)
        ]
        if len(points) > 1:
            snapshot.append_stroke(_polyline(points), _line(), color("1"))


@dataclass(frozen=True, slots=True)
class Mark:
    ago: int
    label: str


class Chart(_Drawing):
    """Uso no último minuto, dividido por quem usou."""

    __gtype_name__ = "GerenciadorChart"
    LEFT, TOP, BOTTOM = 72, 28, 28
    NAME_MIN_HEIGHT = 26

    def __init__(self):
        super().__init__(accessible_role=Gtk.AccessibleRole.IMG, hexpand=True)
        self._view: View | None = None
        self._colors: dict[str, str] = {}
        self._mark: Mark | None = None
        self._pointer: float | None = None
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, _y: self._point(x))
        motion.connect("leave", lambda _c: self._point(None))
        self.add_controller(motion)

    def show_view(self, view: View, colors: dict[str, str], mark: Mark | None) -> None:
        self._view, self._colors, self._mark = view, colors, mark
        self.update_property(
            [Gtk.AccessibleProperty.LABEL],
            [f"{view.title}. Agora: {view.value}. Os valores estão na tabela abaixo."],
        )
        self.queue_draw()

    def _point(self, x: float | None) -> None:
        self._pointer = x
        self.queue_draw()

    def do_measure(self, orientation, _for_size):
        if orientation == Gtk.Orientation.VERTICAL:
            return 280, 320, -1, -1
        return 360, 640, -1, -1

    def do_snapshot(self, snapshot):
        view = self._view
        if not view:
            return
        width = self.get_width() - self.LEFT
        height = self.get_height() - self.TOP - self.BOTTOM
        ink = self.get_color()
        dim = ink.copy()
        dim.alpha = 0.7
        faint = ink.copy()
        faint.alpha = 0.14

        def x_of(ago: float) -> float:
            return self.LEFT + width * (1 - ago / WINDOW)

        def y_of(value: float) -> float:
            return self.TOP + height * (1 - min(value, view.top) / view.top)

        for tick in view.ticks:
            y = round(y_of(tick))
            snapshot.append_color(faint, _rect(self.LEFT, y, width, 1))
            self._text(snapshot, tick_label(tick, view.format), self.LEFT - 10, y, dim, align=1.0, middle=True)

        bottom = self.TOP + height + 6
        self._text(snapshot, "há 60 segundos", self.LEFT, bottom, dim)
        self._text(snapshot, "há 30 segundos", self.LEFT + width / 2, bottom, dim, align=0.5)
        self._text(snapshot, "agora", self.LEFT + width, bottom, dim, align=1.0)

        snapshot.push_clip(_rect(self.LEFT, 0, width, self.get_height()))
        bands = self._draw_areas(snapshot, view, x_of, y_of)
        snapshot.pop()

        if self._mark and self._mark.ago <= WINDOW:
            x = round(x_of(self._mark.ago))
            snapshot.append_color(dim, _rect(x, self.TOP - 8, 1, height + 8))
            late = self._mark.ago < WINDOW / 2
            self._text(snapshot, self._mark.label, x, 0, ink, align=1.0 if late else 0.0, bold=True)

        if self._pointer is not None and self._pointer >= self.LEFT:
            self._draw_tip(snapshot, view, x_of, height, ink)
        else:
            mark = x_of(self._mark.ago) if self._mark else None
            for name, top, base in bands:
                self._draw_name(snapshot, name, top, base, mark, ink)

    def _draw_areas(self, snapshot, view, x_of, y_of):
        xs = [x_of(ago) for ago in view.times]
        floor = [0.0] * len(xs)
        bands, lines = [], []
        for series in view.series:
            ceiling = [f + v for f, v in zip(floor, series.values)]
            top = [(x, y_of(v)) for x, v in zip(xs, ceiling)]
            base = [(x, y_of(v)) for x, v in zip(xs, floor)]
            bands.append((series.name, top, base))
            if len(xs) > 1:
                name = self._colors[series.key]
                snapshot.append_fill(
                    _polyline(top + base[::-1], close=True), Gsk.FillRule.WINDING, color(name, 0.22)
                )
                lines.append((_polyline(top), color(name)))
            floor = ceiling
        for path, rgba in reversed(lines):
            snapshot.append_stroke(path, _line(), rgba)
        return bands

    def _draw_name(self, snapshot, name, top, base, mark, ink):
        """Escreve o nome dentro da faixa, e só onde ele não cruza nenhuma linha."""
        layout = self._layout(name)
        width, height = layout.get_pixel_size()
        for end in (top[-1][0] - 10, *(() if mark is None else (mark - 10,))):
            start = end - width
            if start < top[0][0] or (mark is not None and start - 6 < mark < end + 6):
                continue
            first = max(i for i, (x, _) in enumerate(top) if x <= start)
            last = min(i for i, (x, _) in enumerate(top) if x >= end) + 1
            ceiling = max(y for _, y in top[first:last])
            floor = min(y for _, y in base[first:last])
            if floor - ceiling >= self.NAME_MIN_HEIGHT:
                self._draw_layout(snapshot, layout, start, (ceiling + floor - height) / 2, ink)
                return

    def _draw_tip(self, snapshot, view, x_of, height, ink):
        nearest = min(range(len(view.times)), key=lambda i: abs(x_of(view.times[i]) - self._pointer))
        ago = round(view.times[nearest])
        x = x_of(view.times[nearest])
        snapshot.append_color(ink, _rect(round(x), self.TOP, 1, height))

        rows = [("agora" if ago == 0 else f"há {ago} s", view.format(view.totals[nearest]), None)]
        rows += [
            (s.name, view.format(s.values[nearest]), self._colors[s.key]) for s in reversed(view.series)
        ]
        layouts = [
            (self._layout(left, bold=not c), self._layout(right, bold=not c), c) for left, right, c in rows
        ]
        line = max(l.get_pixel_size()[1] for l, _, _ in layouts) + 4
        inner = max(l.get_pixel_size()[0] + r.get_pixel_size()[0] + 44 for l, r, _ in layouts)
        box_width, box_height = inner + 24, line * len(rows) + 20
        left = x + 12 if x + 12 + box_width <= self.get_width() else x - 12 - box_width
        top = self.TOP + 8

        dark = Adw.StyleManager.get_default().get_dark()
        background = Gdk.RGBA()
        background.parse("#2e2e32" if dark else "#ffffff")
        border = ink.copy()
        border.alpha = 0.3
        _pill(snapshot, left - 1, top - 1, box_width + 2, box_height + 2, border, 11)
        _pill(snapshot, left, top, box_width, box_height, background, 10)
        for i, (name, value, c) in enumerate(layouts):
            y = top + 10 + i * line
            if c:
                _pill(snapshot, left + 12, y + line / 2 - 4, 14, 4, color(c))
            self._draw_layout(snapshot, name, left + (34 if c else 12), y, ink)
            self._draw_layout(snapshot, value, left + box_width - 12 - value.get_pixel_size()[0], y, ink)

    def _layout(self, text: str, bold: bool = False):
        layout = self.create_pango_layout(text)
        if bold:
            layout.set_markup(f"<b>{_escape(text)}</b>")
        return layout

    def _draw_layout(self, snapshot, layout, x, y, rgba):
        snapshot.save()
        snapshot.translate(Graphene.Point().init(x, y))
        snapshot.append_layout(layout, rgba)
        snapshot.restore()

    def _text(self, snapshot, text, x, y, rgba, align=0.0, middle=False, bold=False):
        layout = self._layout(text, bold)
        width, height = layout.get_pixel_size()
        self._draw_layout(snapshot, layout, x - width * align, y - height / 2 if middle else y, rgba)


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;")
