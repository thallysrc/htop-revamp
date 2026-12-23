#!/bin/sh
# Coloca o app no menu do usuário atual. Não precisa de administrador.
# Para desfazer: ./instalar.sh --remover
set -eu
here=$(dirname "$(readlink -f "$0")")
id=io.github.thallysrc.GerenciadorDeTarefas
data=${XDG_DATA_HOME:-$HOME/.local/share}
entry=$data/applications/$id.desktop
icon=$data/icons/hicolor/scalable/apps/$id.svg

if [ "${1:-}" = "--remover" ]; then
  rm -f "$entry" "$icon"
  echo "Removido do menu."
  exit 0
fi

/usr/bin/python3 - <<'PY' || { echo "Instale antes: sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1" >&2; exit 1; }
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk
assert (Gtk.get_major_version(), Gtk.get_minor_version()) >= (4, 14), "precisa do GTK 4.14 ou mais novo"
assert (Adw.get_major_version(), Adw.get_minor_version()) >= (1, 4), "precisa da libadwaita 1.4 ou mais nova"
PY

mkdir -p "$(dirname "$entry")" "$(dirname "$icon")"
sed "s|^Exec=.*|Exec=\"$here/gerenciador-de-tarefas\"|" "$here/data/$id.desktop" > "$entry"
cp "$here/data/$id.svg" "$icon"
echo "Pronto. Procure por \"Gerenciador de tarefas\" no menu."
