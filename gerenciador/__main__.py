from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME  # noqa: E402
from .ui.window import Window  # noqa: E402


class Application(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.set_accels_for_action("window.close", ["<Control>q", "<Control>w"])
        self.set_accels_for_action("win.find", ["<Control>f"])

    def do_startup(self):
        Adw.Application.do_startup(self)
        # A paleta é uma só, escura.
        self.get_style_manager().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        provider = Gtk.CssProvider()
        provider.load_from_path(str(Path(__file__).parent / "ui" / "style.css"))
        Gtk.StyleContext.add_provider_for_display(
            # Acima dos temas que o usuário instala, para a paleta valer em qualquer sistema.
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1
        )
        Gtk.Window.set_default_icon_name(APP_ID)

    def do_activate(self):
        (self.get_active_window() or Window(self)).present()


def main() -> int:
    GLib.set_application_name(APP_NAME)
    return Application().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
