#!/usr/bin/env bash
# Make `silvia` a command in every new shell on Linux / WSL / macOS, without
# activating the virtual environment.
#
# Symlinks the venv's `silvia` entry point into ~/.local/bin (or $BIN_DIR).
# Dependencies stay in the venv; the install is editable, so code changes in
# the repo apply immediately. Nothing is installed globally and no root is
# needed.
#
# The venv is .venv-linux/ (a Windows .venv/ in the same checkout, e.g. under
# WSL's /mnt/c, cannot be used from Linux). Created if missing.
#
#   bash scripts/install_silvia_command.sh             # install
#   bash scripts/install_silvia_command.sh --uninstall # remove the symlink
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="${SILVIA_VENV:-$REPO/.venv-linux}"
BIN_DIR="${BIN_DIR:-$HOME/.local/bin}"
TARGET="$BIN_DIR/silvia"

if [[ "${1:-}" == "--uninstall" ]]; then
    if [[ -L "$TARGET" && "$(readlink "$TARGET")" == "$VENV/bin/silvia" ]]; then
        rm "$TARGET"
        echo "Removed $TARGET"
    elif [[ -e "$TARGET" ]]; then
        echo "$TARGET does not point at $VENV; left it alone." >&2
    else
        echo "No launcher at $TARGET."
    fi
    echo "Done. The project and its venv are untouched."
    exit 0
fi

if [[ ! -x "$VENV/bin/silvia" ]]; then
    echo "No $VENV/bin/silvia yet: creating the venv and installing SILVIA into it..."
    [[ -x "$VENV/bin/python" ]] || python3 -m venv "$VENV" \
        || { echo "Could not create $VENV (on Debian/Ubuntu: sudo apt install python3-venv)" >&2; exit 1; }
    "$VENV/bin/python" -m pip install -e "$REPO"
fi

mkdir -p "$BIN_DIR"
if [[ -e "$TARGET" && ! -L "$TARGET" ]]; then
    echo "Warning: replacing the existing file $TARGET" >&2
fi
ln -sfn "$VENV/bin/silvia" "$TARGET"
echo "Installed $TARGET -> $VENV/bin/silvia"

"$TARGET" --version
case ":$PATH:" in
    *":$BIN_DIR:"*) echo "Open a new shell anywhere and run: silvia status" ;;
    *) echo "$BIN_DIR is not on your PATH. Add this line to ~/.bashrc (or ~/.zshrc), then open a new shell:"
       echo "    export PATH=\"$BIN_DIR:\$PATH\"" ;;
esac
