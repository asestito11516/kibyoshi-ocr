#!/bin/bash
set -e
cd "$(dirname "$0")"

failed() {
    echo
    echo 'Setup or startup failed. Check the message above, then run Start-Mac again.'
    read -r -p 'Press Return to close this window. ' ignored
}
trap failed ERR
if [ "$(uname -s)" != Darwin ] || [ "$(sw_vers -productVersion | cut -d. -f1)" -lt 13 ]; then
    echo 'Kibyoshi OCR needs macOS 13 or newer.'
    false
fi
export KIBYOSHI_HOME="${KIBYOSHI_HOME:-$HOME/Library/Application Support/KibyoshiOCR}"
runtime="$KIBYOSHI_HOME/runtime"
mkdir -p "$runtime/tools"
uv="$runtime/tools/uv"
if [ ! -x "$uv" ]; then
    case "$(uname -m)" in
        arm64)
            target=aarch64-apple-darwin
            checksum=fd5de59c5e2bb987ee79ecfc4176973a0ad0befa8a8833e2dbf09a17678a6c21 ;;
        x86_64)
            target=x86_64-apple-darwin
            checksum=75e3ab5a3697d6dcc63c1a164d22e1737b7f3d14f81ee0a139eae6727f95def5 ;;
        *) echo 'This Mac processor is not supported.'; false ;;
    esac
    echo 'First-time setup: downloading the Python setup tool...'
    archive="$runtime/tools/uv.tar.gz"
    /usr/bin/curl --fail --location --retry 3 --connect-timeout 20 \
        "https://github.com/astral-sh/uv/releases/download/0.13.15/uv-$target.tar.gz" -o "$archive"
    if [ "$(/usr/bin/shasum -a 256 "$archive" | cut -d' ' -f1)" != "$checksum" ]; then
        echo 'The setup tool download is incomplete or changed. Run Start-Mac again.'
        false
    fi
    /usr/bin/tar -xOf "$archive" "uv-$target/uv" > "$uv.part"
    chmod 700 "$uv.part"
    mv "$uv.part" "$uv"
    rm "$archive"
fi
export UV_PYTHON_INSTALL_DIR="$runtime/python"
export UV_DATA_DIR="$runtime/uv-data"
export UV_PYTHON_BIN_DIR="$runtime/bin"
export UV_CACHE_DIR="$runtime/cache"
export UV_LINK_MODE=copy
export PYTHONUTF8=1
unset PYTHONHOME PYTHONPATH UV_PYTHON_PREFERENCE
environment="$runtime/env"
python="$environment/bin/python"
if [ ! -x "$python" ]; then
    echo 'First-time setup: downloading a private Python runtime...'
    "$uv" --no-config venv --managed-python --python 3.13.7 "$environment"
fi
"$python" scripts/start_editor.py --uv "$uv" "$@"
