#!/usr/bin/env bash
# Launch only a separately built Linux diagnostic binary, never the installed one.
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: bash $0 /absolute/path/to/dev-bambu-studio [baseline|no-dmabuf|software-gl]" >&2
    exit 2
fi
if [[ "$1" != /* || ! -x "$1" || ! -f "$1" ]]; then
    echo "Supply an absolute path to an executable development build or AppImage." >&2
    exit 2
fi
if [[ $EUID == 0 ]]; then
    echo "Run the diagnostic build as your normal desktop user, not root." >&2
    exit 2
fi
binary=$(realpath -- "$1")
case "$binary" in
    /usr/*|/app/*|/opt/*|/var/lib/flatpak/*|*/.local/share/flatpak/*|*/.var/app/com.bambulab.BambuStudio/*)
        echo "Refusing to launch an installed/system copy; use a separate development build." >&2
        exit 2
        ;;
esac
mode=${2:-baseline}
case "$mode" in
    baseline|no-dmabuf|software-gl) ;;
    *) echo "Unknown diagnostic mode: $mode" >&2; exit 2 ;;
esac

# Private local logs and a new home/profile for each experiment.
umask 077
original_home=$HOME
root="$original_home/.local/share/bambu-stability"
mkdir -p "$root"
run=$(mktemp -d "$root/run.XXXXXXXX")
mkdir -p "$run"/{home,config,cache,data,state,profile}
# Retain existing X11 credentials when the desktop uses ~/.Xauthority.
if [[ -z ${XAUTHORITY:-} && -f "$original_home/.Xauthority" ]]; then
    export XAUTHORITY="$original_home/.Xauthority"
fi

export HOME="$run/home"
export XDG_CONFIG_HOME="$run/config"
export XDG_CACHE_HOME="$run/cache"
export XDG_DATA_HOME="$run/data"
export XDG_STATE_HOME="$run/state"
export BAMBU_STABILITY_TRACE=1
unset WEBKIT_DISABLE_DMABUF_RENDERER LIBGL_ALWAYS_SOFTWARE
case "$mode" in
    no-dmabuf) export WEBKIT_DISABLE_DMABUF_RENDERER=1 ;;
    software-gl) export LIBGL_ALWAYS_SOFTWARE=1 ;;
esac

printf 'Diagnostic mode: %s\nIsolated run directory: %s\nTrace: %s/stderr.log\n' "$mode" "$run" "$run"
printf 'Do not sign in to a printer account or send a print from this diagnostic instance.\n'
exec "$binary" --datadir "$run/profile" 2>"$run/stderr.log"
