#!/usr/bin/env bash
# ClipMaker: run this file to start (Mac: double-click it). Keep the window open while you use ClipMaker.
cd "$(dirname "$0")" || exit 1

find_uv() {
  if command -v uv >/dev/null 2>&1; then command -v uv; return; fi
  for candidate in "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv"; do
    if [ -x "$candidate" ]; then echo "$candidate"; return; fi
  done
}

UV="$(find_uv)"
if [ -z "$UV" ]; then
  echo
  echo "ClipMaker needs uv, a small free tool that sets up Python for it (about 30 MB)."
  printf "Install uv now? (y/n) "
  read -r answer
  case "$answer" in
    y|Y|yes|YES)
      if command -v curl >/dev/null 2>&1; then
        curl -LsSf https://astral.sh/uv/install.sh | sh
      else
        wget -qO- https://astral.sh/uv/install.sh | sh
      fi
      ;;
    *)
      echo "OK, nothing was installed. ClipMaker can't start without uv."
      exit 1
      ;;
  esac
  UV="$(find_uv)"
  if [ -z "$UV" ]; then
    echo "uv didn't install. See README.md, section 'If something goes wrong'."
    exit 1
  fi
fi

echo "Getting ClipMaker ready. The first time takes a few minutes; after that it's quick."
if ! "$UV" sync --frozen --no-dev; then
  echo
  echo "Setting up didn't finish. Check your internet connection and run this file again."
  exit 1
fi
exec "$UV" run --frozen --no-dev --no-sync python -m backend.main
