#!/bin/sh
# Local development only. Never sources the production .env file.
set -eu
cd "$(dirname "$0")/.."
umask 077
mkdir -p .runtime
export npm_config_registry="${VOYAGE_NPM_REGISTRY:-https://registry.npmjs.org}"
export PYTHON_DOTENV_DISABLED=1
if [ ! -x .runtime/venv/bin/python ]; then
  if command -v uv >/dev/null; then
    uv venv --python 3.12 .runtime/venv
  else
    python3.12 -m venv .runtime/venv
  fi
fi
python=.runtime/venv/bin/python
if command -v uv >/dev/null; then
  uv pip install --python "$python" -r requirements-dev.txt
else
  "$python" -m pip install -r requirements-dev.txt
fi
install_node() {
  dir="$1"
  if [ ! -d "$dir/node_modules" ] || ! cmp -s "$dir/package-lock.json" ".runtime/$dir.lock"; then
    npm ci --prefix "$dir" --no-fund --no-audit
    cp "$dir/package-lock.json" ".runtime/$dir.lock"
  fi
}
install_node frontend
case " $* " in
  *" --no-assistant "*) ;;
  *) install_node bridge ;;
esac
# Vite reads VITE_* variables by design. Never embed provider keys in generated assets.
export VITE_API_BASE="" VITE_API_TARGET="http://127.0.0.1:18926"
case " $* " in
  *" --check "*)
    .runtime/venv/bin/ruff check
    npm --prefix frontend run type-check
    npm --prefix frontend run build:mp-weixin
    npm --prefix frontend run build:app
    ;;
esac
npm --prefix frontend run build:h5
exec "$python" -m scripts.preview "$@"
