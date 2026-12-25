#!/bin/sh
# Builds dist/Solderscope-x86_64.AppImage. Needs: uv, curl, mksquashfs, dpkg-deb.
# Python packages and X11 libraries are pinned and do not come from the build machine.
set -eu
cd "$(dirname "$0")/.."

PYTHON=3.12
UBUNTU=http://archive.ubuntu.com/ubuntu
RUNTIME=https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64

work=build/appimage
app=$work/AppDir
rm -rf build/appimage
mkdir -p "$work/debs" "$app/usr/share/applications" "$app/usr/share/icons/hicolor/scalable/apps" dist

echo "Python and packages"
uv python install --quiet --install-dir "$work/python" "$PYTHON"
cp -a "$(find "$work/python" -maxdepth 1 -type d -name "cpython-$PYTHON.*")"/. "$app/usr/"
rm -f "$app"/usr/lib/python$PYTHON/EXTERNALLY-MANAGED
uv pip install --quiet --python "$app/usr/bin/python$PYTHON" --link-mode copy \
    --only-binary :all: --python-platform x86_64-manylinux_2_28 \
    -r packaging/requirements.txt
uv pip install --quiet --python "$app/usr/bin/python$PYTHON" --link-mode copy --no-deps .

echo "X11 helper libraries"
site=$app/usr/lib/python$PYTHON/site-packages
qt=$site/PySide6/Qt
grep -v '^#' packaging/bundled-libs.txt | while read -r sum path; do
    deb=$work/debs/$(basename "$path")
    curl -fsSL --retry 3 -o "$deb" "$UBUNTU/$path"
    echo "$sum  $deb" | sha256sum --quiet -c -
    dpkg-deb -x "$deb" "$work/debs/root"
done
for lib in "$work"/debs/root/usr/lib/x86_64-linux-gnu/lib*.so.*; do
    [ -L "$lib" ] && cp -L "$lib" "$qt/lib/"
done
# Let the copies find each other without touching LD_LIBRARY_PATH, which would
# leak into every program that Solderscope starts.
for lib in "$qt"/lib/libxcb-* "$qt"/lib/libxkbcommon*; do
    uvx --quiet patchelf --set-rpath '$ORIGIN' "$lib"
done
mkdir -p "$app/usr/share/licenses/solderscope"
for d in "$work"/debs/root/usr/share/doc/*/; do
    cp -L "$d/copyright" "$app/usr/share/licenses/solderscope/$(basename "$d").txt"
done
cp LICENSE THIRD_PARTY.md "$app/usr/share/licenses/solderscope/"

echo "Removing what is not used"
(
    cd "$site/PySide6"
    rm -rf Qt/qml Qt/translations Qt/libexec Qt/metatypes include typesystems glue scripts doc \
        support/*.txt ./*.pyi ./assistant ./designer ./linguist ./lrelease ./lupdate ./qml* \
        ./svgtoqml ./balsam* ./qsb ./uic ./rcc QtAsyncio
    for so in Qt*.abi3.so; do
        case $so in
            QtCore.*|QtGui.*|QtWidgets.*|QtSvg.*|QtTest.*|QtDBus.*) ;;
            *) rm "$so" ;;
        esac
    done
    cd Qt/lib
    rm -rf cmake objects-* ./*.a ./*.prl
    for so in libQt6*; do
        case $so in
            libQt6Core.*|libQt6Gui.*|libQt6Widgets.*|libQt6Svg.*|libQt6Test.*|libQt6DBus.*) ;;
            libQt6XcbQpa.*|libQt6OpenGL.*|libQt6Wayland*Client*|libQt6WlShell*) ;;
            *) rm "$so" ;;
        esac
    done
    cd ../plugins
    for d in *; do
        case $d in
            platforms|platforminputcontexts|imageformats|iconengines) ;;
            xcbglintegrations|wayland-*-client|wayland-shell-integration) ;;
            platformthemes) ;;
            *) rm -rf "$d" ;;
        esac
    done
    rm -f platforms/libqeglfs.so platforms/libqlinuxfb.so platforms/libqvnc.so \
        platforms/libqvkkhrdisplay.so platforms/libqminimalegl.so \
        platforminputcontexts/libqtvirtualkeyboardplugin.so imageformats/libqpdf.so \
        platformthemes/libqgtk3.so
)
(
    cd "$app/usr"
    rm -rf include share/man share/terminfo lib/pkgconfig lib/tcl* lib/tk* lib/itcl* lib/thread* \
        lib/libtcl* lib/libtk* "lib/python$PYTHON/test" "lib/python$PYTHON/idlelib" \
        "lib/python$PYTHON/tkinter" "lib/python$PYTHON/turtledemo" "lib/python$PYTHON/ensurepip" \
        "lib/python$PYTHON/lib2to3" lib/python$PYTHON/config-* \
        "lib/python$PYTHON/site-packages/pip" lib/python$PYTHON/site-packages/pip-* \
        "lib/python$PYTHON/site-packages/numpy/_core/include"
    find . -name tests -path '*numpy*' -prune -exec rm -rf {} +
    find . -name __pycache__ -prune -exec rm -rf {} +
    find bin -mindepth 1 ! -name "python$PYTHON" -delete
)
# The image is read-only: compile now, or every start would be slow.
"$app/usr/bin/python$PYTHON" -m compileall -q --invalidation-mode unchecked-hash \
    "$app/usr/lib/python$PYTHON"

echo "AppImage"
cp packaging/solderscope.desktop "$app/usr/share/applications/"
cp packaging/solderscope.svg "$app/usr/share/icons/hicolor/scalable/apps/"
cp packaging/solderscope.desktop packaging/solderscope.svg "$app/"
ln -s solderscope.svg "$app/.DirIcon"
cat > "$app/AppRun" <<RUN
#!/bin/sh
here=\$(dirname "\$(readlink -f "\$0")")
# Plugins and styles meant for the system's own Qt would clash with this one.
unset QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH QT_STYLE_OVERRIDE
exec "\$here/usr/bin/python$PYTHON" -I -m solderscope "\$@"
RUN
chmod +x "$app/AppRun"
curl -fsSL --retry 3 -o "$work/runtime" "$RUNTIME"
mksquashfs "$app" "$work/fs" -root-owned -noappend -quiet -no-progress -comp zstd \
    -Xcompression-level 19 -b 256K
out=dist/Solderscope-x86_64.AppImage
cat "$work/runtime" "$work/fs" > "$out"
chmod +x "$out"
(cd dist && sha256sum Solderscope-x86_64.AppImage > SHA256SUMS)
ls -lh "$out"
