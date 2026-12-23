#!/bin/sh
# Instala o app para o usuário atual, sem administrador. Rodar de novo atualiza.
#
#   curl -fsSL https://raw.githubusercontent.com/thallysrc/htop-revamp/master/instalar.sh | sh
#
# Para remover, acrescente no fim:  -s -- --remover
set -eu

source_url=https://github.com/thallysrc/htop-revamp/archive/refs/heads/master.tar.gz
id=io.github.thallysrc.GerenciadorDeTarefas
data=${XDG_DATA_HOME:-$HOME/.local/share}
app=$data/htop-revamp
link=$HOME/.local/bin/htop-revamp
entry=$data/applications/$id.desktop
icon=$data/icons/hicolor/scalable/apps/$id.svg

remove() {
  rm -rf "$app/gerenciador"
  rm -f "$app/htop-revamp" "$link" "$entry" "$icon"
  rmdir "$app" 2>/dev/null || true
  echo "Removido."
}

check_libraries() {
  /usr/bin/python3 - 2>/dev/null <<'PY' && return
import sys, gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk
new = (Gtk.MAJOR_VERSION, Gtk.MINOR_VERSION) >= (4, 14) and (Adw.MAJOR_VERSION, Adw.MINOR_VERSION) >= (1, 4)
sys.exit(0 if new and sys.version_info >= (3, 11) else 3)
PY
  if [ $? -eq 3 ]; then
    echo "Seu sistema é antigo para este app. Ele precisa de Python 3.11, GTK 4.14 e libadwaita 1.4, ou mais novos." >&2
    exit 1
  fi
  echo "Faltam bibliotecas. Instale com o comando abaixo e tente de novo:" >&2
  if command -v apt >/dev/null; then
    echo "  sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1" >&2
  elif command -v dnf >/dev/null; then
    echo "  sudo dnf install python3-gobject gtk4 libadwaita gobject-introspection" >&2
  elif command -v pacman >/dev/null; then
    echo "  sudo pacman -S python-gobject gtk4 libadwaita" >&2
  elif command -v zypper >/dev/null; then
    echo "  sudo zypper install python3-gobject typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1" >&2
  else
    echo "  PyGObject, GTK 4 e libadwaita" >&2
  fi
  exit 1
}

install_app() {
  check_libraries
  temporary=$(mktemp -d)
  trap 'rm -rf "$temporary"' EXIT

  # Dentro do repositório usa os arquivos dali; pelo curl, baixa.
  if [ -f "$0" ] && [ -d "$(dirname "$0")/gerenciador" ]; then
    from=$(dirname "$(readlink -f "$0")")
  else
    echo "Baixando…"
    curl -fsSL "$source_url" -o "$temporary/app.tar.gz"
    tar -xzf "$temporary/app.tar.gz" -C "$temporary" --strip-components=1
    from=$temporary
  fi

  mkdir -p "$app" "$(dirname "$link")" "$(dirname "$entry")" "$(dirname "$icon")"
  rm -rf "$app/gerenciador"
  cp -R "$from/gerenciador" "$app/gerenciador"
  cp "$from/htop-revamp" "$app/htop-revamp"
  ln -sf "$app/htop-revamp" "$link"
  cp "$from/data/$id.svg" "$icon"
  sed "s|^Exec=.*|Exec=\"$app/htop-revamp\"|" "$from/data/$id.desktop" > "$entry"
  # Avisa o sistema que há ícone novo.
  touch "$data/icons/hicolor"
  echo "Pronto. Procure por \"Gerenciador de tarefas\" no menu."
}

# Fica no fim para um download pela metade não executar nada.
case ${1:-} in
  "") install_app ;;
  --remover) remove ;;
  *) echo "Opção desconhecida: $1" >&2; exit 1 ;;
esac
