#!/bin/sh
# Installs Solderscope for the current user. No root needed.
#   sh install.sh               install or update
#   sh install.sh --uninstall   remove it again (your captures stay)
# It only ever deletes the files it made itself, by name.
set -eu

repo=https://github.com/Laurids15/solderscope
name=Solderscope-x86_64.AppImage
data=${XDG_DATA_HOME:-$HOME/.local/share}
dir=$data/solderscope
bin=$HOME/.local/bin
apps=$data/applications
icons=$data/icons/hicolor/scalable/apps

say() { printf '%s\n' "$*"; }
die() { say "Error: $*" >&2; exit 1; }

if [ "${1:-}" = "--uninstall" ]; then
    rm -f "${dir:?}/${name:?}" "${bin:?}/solderscope" "${apps:?}/solderscope.desktop" \
        "${icons:?}/solderscope.svg"
    rmdir "$dir" 2>/dev/null || true
    say "Solderscope is removed. Your captures are untouched."
    if [ -e /etc/udev/rules.d/70-solderscope.rules ]; then
        say "To remove the USB rule too: sudo rm /etc/udev/rules.d/70-solderscope.rules"
    fi
    exit 0
fi

[ "$(uname -s)" = Linux ] || die "Solderscope runs on Linux."
[ "$(uname -m)" = x86_64 ] || die "the ready-made file is for x86_64. On other machines, see \"Run from source\" in the README."

tmp=$(mktemp -d)
clean() {
    rm -f "${tmp:?}/${name:?}" "${tmp:?}/SHA256SUMS" "${tmp:?}/launcher" \
        "${tmp:?}/squashfs-root/solderscope.svg" "${tmp:?}/squashfs-root/solderscope.desktop"
    rmdir "$tmp/squashfs-root" "$tmp" 2>/dev/null || true
}
trap clean EXIT

fetch() {
    if command -v curl >/dev/null; then curl -fL --progress-bar -o "$2" "$1"
    elif command -v wget >/dev/null; then wget -q --show-progress -O "$2" "$1"
    else die "install curl or wget first."
    fi || die "could not download $1"
}

if [ -n "${SOLDERSCOPE_FILE:-}" ]; then
    cp "$SOLDERSCOPE_FILE" "$tmp/$name"
else
    say "Downloading Solderscope"
    fetch "$repo/releases/latest/download/$name" "$tmp/$name"
    fetch "$repo/releases/latest/download/SHA256SUMS" "$tmp/SHA256SUMS"
    (cd "$tmp" && sha256sum -c SHA256SUMS >/dev/null) || die "the download is damaged. Try again."
fi
chmod +x "$tmp/$name"
for f in solderscope.svg solderscope.desktop; do
    (cd "$tmp" && "./$name" --appimage-extract "$f" >/dev/null) || die "could not read the file."
done

# AppImages need FUSE to start. Without it, they can unpack themselves on each start.
prefix=""
if ! "$tmp/$name" --version >/dev/null 2>&1; then
    prefix="APPIMAGE_EXTRACT_AND_RUN=1 "
    APPIMAGE_EXTRACT_AND_RUN=1 "$tmp/$name" --version >/dev/null ||
        die "Solderscope does not start on this system. Please open an issue: $repo/issues"
    say "FUSE is missing, so starting takes a few seconds longer."
fi

mkdir -p "$dir" "$bin" "$apps" "$icons"
mv -f "$tmp/$name" "$dir/$name"
printf '#!/bin/sh\n%sexec "%s" "$@"\n' "$prefix" "$dir/$name" > "$tmp/launcher"
chmod +x "$tmp/launcher"
mv -f "$tmp/launcher" "$bin/solderscope"
cp "$tmp/squashfs-root/solderscope.svg" "$icons/solderscope.svg"
sed "s|^Exec=.*|Exec=\"$bin/solderscope\"|" "$tmp/squashfs-root/solderscope.desktop" \
    > "$apps/solderscope.desktop"
if command -v update-desktop-database >/dev/null; then
    update-desktop-database "$apps" 2>/dev/null || true
fi

say "Installed $("$bin/solderscope" --version). Find it in your app menu."
case ":$PATH:" in
    *":$bin:"*) ;;
    *) say "To start it from a terminal: $bin/solderscope" ;;
esac
