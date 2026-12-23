from __future__ import annotations

import threading
import time
import traceback
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .. import APP_NAME, actions, docker, installed
from ..docker import DockerError
from ..model import App, Container, Snapshot
from ..monitor import Monitor
from ..reading import MB, WINDOW, size
from .apps import AppsPage
from .containers import ContainersPage
from .performance import PerformancePage

INTERVAL = 2.0
_CLOSE_PATIENCE = 8.0


class Sampler(threading.Thread):
    """Mede fora da linha principal, para a janela nunca engasgar."""

    def __init__(self, deliver: Callable[[Snapshot], bool], fail: Callable[[str], bool]):
        super().__init__(daemon=True, name="monitor")
        self._deliver, self._fail = deliver, fail
        self._stopping = threading.Event()
        self._stale_catalog = threading.Event()

    def stop(self) -> None:
        self._stopping.set()

    def reload_catalog(self) -> None:
        self._stale_catalog.set()

    def run(self) -> None:
        monitor = Monitor(installed.catalog())
        # A primeira leitura só serve de base: uso é a diferença entre duas.
        base_only = True
        wait = 0.0
        while not self._stopping.wait(wait):
            wait = 0.5 if base_only else INTERVAL
            try:
                if self._stale_catalog.is_set():
                    self._stale_catalog.clear()
                    monitor.catalog = installed.catalog()
                snapshot = monitor.sample()
            except Exception as error:
                traceback.print_exc()
                GLib.idle_add(self._fail, str(error))
            else:
                if not base_only:
                    GLib.idle_add(self._deliver, snapshot)
                base_only = False


@dataclass(slots=True)
class _Closing:
    app: App
    deadline: float


class Window(Adw.ApplicationWindow):
    def __init__(self, application: Adw.Application):
        super().__init__(application=application, title=APP_NAME, default_width=1180, default_height=820)
        self.set_size_request(980, 600)
        self._history: deque[Snapshot] = deque(maxlen=int(WINDOW / INTERVAL) + 1)
        self._closing: list[_Closing] = []

        self._apps = AppsPage(self)
        self._stack = Adw.ViewStack(vexpand=True)
        for page, name, title, icon in (
            (self._apps, "apps", "Aplicativos", "view-grid-symbolic"),
            (ContainersPage(self), "containers", "Contêineres", "package-x-generic-symbolic"),
            (PerformancePage(), "performance", "Desempenho", "power-profile-performance-symbolic"),
        ):
            self._stack.add_titled_with_icon(page, name, title, icon)
        self._stack.connect("notify::visible-child", lambda *_: self._refresh())

        self._problem = Adw.Banner()
        self._loading = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self._loading.add_named(Adw.StatusPage(title="Medindo o computador…"), "loading")
        self._loading.add_named(self._stack, "ready")
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body.append(self._problem)
        body.append(self._loading)
        self._toasts = Adw.ToastOverlay(child=body)

        view = Adw.ToolbarView(content=self._toasts)
        switcher = Adw.ViewSwitcher(stack=self._stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        view.add_top_bar(Adw.HeaderBar(title_widget=switcher))
        self.set_content(view)

        find = Gio.SimpleAction.new("find", None)
        find.connect("activate", self._find)
        self.add_action(find)

        self._sampler = Sampler(self._receive, self._show_problem)
        self._installed = Gio.AppInfoMonitor.get()
        self._installed.connect("changed", lambda _m: self._sampler.reload_catalog())
        self.connect("close-request", lambda _w: self._sampler.stop())
        self._sampler.start()

    # O que as abas pedem à janela

    def open_tab(self, name: str) -> None:
        self._stack.set_visible_child_name(name)

    def close_app(self, app: App, force: bool = False) -> None:
        refused = actions.kill(app) if force else actions.close(app)
        if refused:
            self._toast(f"Sem permissão para fechar {app.name} por completo.")
            return
        self._closing = [c for c in self._closing if c.app.key != app.key]
        self._closing.append(_Closing(app, time.monotonic() + _CLOSE_PATIENCE))

    def stop_container(self, c: Container, how: Callable[[str], None]) -> None:
        freed = f"Liberou {size(c.usage.ram)} de memória"
        if c.usage.swap >= MB:
            freed += f" e {size(c.usage.swap)} do disco"

        def restart():
            self._in_background(
                lambda: docker.start(c.id), lambda: self._toast(f"{c.name} foi ligado de novo.")
            )

        self._in_background(
            lambda: how(c.id),
            lambda: self._toast(f"{c.name} foi parado. {freed}.", "Ligar de novo", restart),
        )

    # Medições

    def _receive(self, snapshot: Snapshot) -> bool:
        self._history.append(snapshot)
        self._problem.set_revealed(False)
        self._loading.set_visible_child_name("ready")
        self._check_closing(snapshot)
        if not self.is_suspended():
            self._refresh()
        return GLib.SOURCE_REMOVE

    def _refresh(self) -> None:
        if self._history:
            self._stack.get_visible_child().update(tuple(self._history))

    def _show_problem(self, message: str) -> bool:
        self._problem.set_title(f"A medição falhou e os números podem estar parados: {message}")
        self._problem.set_revealed(True)
        return GLib.SOURCE_REMOVE

    def _check_closing(self, snapshot: Snapshot) -> None:
        waiting = []
        for item in self._closing:
            left = snapshot.app(item.app.key)
            left_ram = left.usage.ram if left else 0
            # Um auxiliar pode sobrar por instantes; o que importa é o principal.
            if not actions.alive(item.app.processes[:1]) and left_ram < item.app.usage.ram * 0.1:
                self._announce_closed(item.app, item.app.usage.ram - left_ram)
            elif time.monotonic() >= item.deadline:
                self._toast(f"{item.app.name} ainda está aberto. Se travou, use Forçar encerramento.")
            else:
                waiting.append(item)
        self._closing = waiting

    def _announce_closed(self, app: App, freed: int) -> None:
        entry = installed.find(app.entry_id) if app.entry_id else None
        self._toast(
            f"{app.name} foi fechado e liberou {size(freed)} de memória." if freed >= MB else f"{app.name} foi fechado.",
            "Abrir de novo" if entry else None,
            lambda: entry.launch([], Gdk.Display.get_default().get_app_launch_context()),
        )

    def _toast(self, text: str, button: str | None = None, run: Callable[[], object] | None = None) -> None:
        toast = Adw.Toast(title=GLib.markup_escape_text(text), timeout=8)
        if button:
            toast.set_button_label(button)
            toast.connect("button-clicked", lambda _t: run())
        self._toasts.add_toast(toast)

    def _in_background(self, work: Callable[[], None], done: Callable[[], None]) -> None:
        def run():
            try:
                work()
            except DockerError as error:
                GLib.idle_add(self._toast, str(error))
            else:
                GLib.idle_add(done)

        threading.Thread(target=run, daemon=True).start()

    def _find(self, *_args) -> None:
        self.open_tab("apps")
        self._apps.search.grab_focus()
