#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: install.sh [--help]

Install LensNado for the current desktop user into:
  ~/.local/bin/lensnado
  ~/.local/share/lensnado/
  ~/.local/share/applications/lensnado.desktop
EOF
}

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
  usage
  exit 0
fi

if [[ "$#" -gt 0 ]]; then
  echo "Unknown option: $1" >&2
  usage >&2
  exit 2
fi

if [[ "$(id -u)" -eq 0 ]]; then
  echo "Run install.sh as a normal desktop user, not root." >&2
  exit 1
fi

if [[ -z "${HOME:-}" || ! -d "$HOME" ]]; then
  echo "HOME must point to an existing user directory." >&2
  exit 1
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
cd -- "$script_dir"

for required_file in lensnado.py lensnado.png; do
  if [[ ! -f "$script_dir/$required_file" ]]; then
    echo "Required file missing: $script_dir/$required_file" >&2
    exit 1
  fi
done

python_bin="${LENSNADO_PYTHON:-/usr/bin/python3}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="$(command -v python3 || true)"
fi
if [[ -z "$python_bin" || ! -x "$python_bin" ]]; then
  echo "Python 3 is required but was not found." >&2
  exit 1
fi

check_runtime() {
  "$python_bin" -c 'from PyQt5 import QtWidgets, QtGui, QtCore'
}

if ! check_runtime 2>/dev/null; then
  install_hint=""
  pkg_cmd=()
  if command -v dnf >/dev/null 2>&1; then
    pkg_cmd=(dnf install -y python3-qt5 qt5-qtimageformats)
    install_hint="sudo dnf install python3-qt5 qt5-qtimageformats"
  elif command -v apt-get >/dev/null 2>&1; then
    pkg_cmd=(apt-get install -y python3-pyqt5 qt5-image-formats-plugins)
    install_hint="sudo apt-get update && sudo apt-get install python3-pyqt5 qt5-image-formats-plugins"
  elif command -v pacman >/dev/null 2>&1; then
    pkg_cmd=(pacman -S --needed python-pyqt5 qt5-imageformats)
    install_hint="sudo pacman -S --needed python-pyqt5 qt5-imageformats"
  else
    echo "Install Python 3, PyQt5, and Qt 5 image format plugins, then rerun this script." >&2
    exit 1
  fi

  if [[ -t 0 ]] && command -v sudo >/dev/null 2>&1; then
    if [[ "${pkg_cmd[0]}" == "apt-get" ]]; then
      sudo apt-get update
    fi
    sudo "${pkg_cmd[@]}"
  else
    echo "PyQt5 runtime bindings are missing for $python_bin." >&2
    echo "Install them with: $install_hint" >&2
    exit 1
  fi
fi

check_runtime

base="$HOME/.local"
app_dir="$base/share/lensnado"
bin_dir="$base/bin"
apps_dir="$base/share/applications"

install -d -m 755 "$app_dir" "$bin_dir" "$apps_dir"
install -m 644 "$script_dir/lensnado.py" "$script_dir/lensnado.png" "$app_dir/"

launcher_tmp=""
desktop_stage=""
cleanup_tmp() {
  if [[ -n "$launcher_tmp" ]]; then
    rm -f "$launcher_tmp"
  fi
  if [[ -n "$desktop_stage" ]]; then
    rm -rf "$desktop_stage"
  fi
}
trap cleanup_tmp EXIT

launcher_tmp="$(mktemp "$bin_dir/.lensnado.XXXXXX")"
desktop_stage="$(mktemp -d "$apps_dir/.lensnado-stage.XXXXXX")"
desktop_tmp="$desktop_stage/lensnado.desktop"

printf '#!/usr/bin/env bash\nset -euo pipefail\nexec %q %q "$%s"\n' \
  "$python_bin" "$app_dir/lensnado.py" "@" > "$launcher_tmp"
chmod 755 "$launcher_tmp"
mv -f "$launcher_tmp" "$bin_dir/lensnado"

cat > "$desktop_tmp" <<DESKTOP
[Desktop Entry]
Type=Application
Name=LensNado
Comment=View images, check transparency and save edited copies
Exec="$bin_dir/lensnado" %F
Icon=$app_dir/lensnado.png
Terminal=false
Categories=Graphics;Viewer;
Keywords=image;viewer;crop;png;transparency;
StartupWMClass=lensnado
MimeType=image/png;image/jpeg;image/webp;image/bmp;image/tiff;image/gif;image/svg+xml;
DESKTOP
chmod 644 "$desktop_tmp"

if command -v desktop-file-validate >/dev/null 2>&1; then
  desktop-file-validate "$desktop_tmp"
fi

mv -f "$desktop_tmp" "$apps_dir/lensnado.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$apps_dir" >/dev/null 2>&1 || true
fi

echo "LensNado installed. Launch from the applications menu or $bin_dir/lensnado"
