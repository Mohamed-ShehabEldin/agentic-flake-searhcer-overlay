#!/bin/bash
cd "$(dirname "$0")" || exit 1
for base in "$HOME"/{miniconda3,miniforge3,anaconda3} /opt/{miniconda3,miniforge3,anaconda3} /opt/homebrew/Caskroom/miniforge/base; do
    if [[ -x "$base/bin/python" ]]; then
        exec "$base/bin/python" -I -u launcher.py "$@"
    fi
done
exec python3 -I -u launcher.py "$@"
