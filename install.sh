#!/bin/sh
# Installs or updates Orvima. Plain sh, so `| sh` and `| bash` both work.
#
#   curl -fsSL https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.sh | sh
#
# Uses uv, pipx or pip, whichever is found first. Git is not needed.
# From a saved copy: ./install.sh [--no-mcp] [version, such as v0.4.0 or main]
set -eu

REPO="https://github.com/Sachitt-AV-08/orvima"
NAME="orvima[mcp]"
VERSION="latest"
for arg in "$@"; do
    case "$arg" in
        --no-mcp) NAME="orvima" ;;
        -*) echo "Unknown option: $arg" >&2; exit 1 ;;
        *) VERSION="$arg" ;;
    esac
done

if [ "$VERSION" = "latest" ]; then
    VERSION=$(curl -fsSL https://api.github.com/repos/Sachitt-AV-08/orvima/releases/latest 2>/dev/null \
        | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -n 1) || true
    if [ -z "$VERSION" ]; then
        echo "Could not look up the latest release, so installing the newest code."
        VERSION="main"
    fi
fi
PACKAGE="$NAME @ $REPO/archive/$VERSION.zip"
echo "Installing Orvima $VERSION..."

if command -v uv >/dev/null 2>&1; then
    set -- uv tool install --force "$PACKAGE"
elif command -v pipx >/dev/null 2>&1; then
    set -- pipx install --force "$PACKAGE"
elif command -v python3 >/dev/null 2>&1; then
    set -- python3 -m pip install --upgrade "$PACKAGE"
else
    set -- false
fi
if ! "$@"; then
    echo >&2
    echo "Orvima was not installed. The easiest way is uv, which brings its own Python." >&2
    echo "Install it, open a new terminal, and run this again:" >&2
    echo "  curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
    exit 1
fi

echo
if command -v orvima >/dev/null 2>&1; then
    echo "Installed: $(orvima --version)"
    echo "  $(command -v orvima)"
else
    echo "Installed. Open a new terminal so it can find the orvima command."
    command -v uv >/dev/null 2>&1 && echo "Still not found? Run: uv tool update-shell"
fi
cat <<EOF

Next:
  orvima doctor                        check your setup
  claude mcp add orvima -- orvima mcp  let Claude Code use your browser
  orvima keys add gemini               add a free AI key, to run tasks without Claude
Cursor and other AI apps: $REPO#readme
EOF
