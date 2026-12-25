# Third-party software

Solderscope's own code is MIT licensed. The AppImage also contains:

| Part | License | Source |
|---|---|---|
| Qt 6 and PySide6 | LGPL-3.0 | https://code.qt.io, https://pypi.org/project/PySide6-Essentials |
| libusb (from libusb-package) | LGPL-2.1 | https://github.com/libusb/libusb |
| Python | PSF-2.0 | https://github.com/astral-sh/python-build-standalone |
| NumPy | BSD-3-Clause | https://github.com/numpy/numpy |
| PyUSB | BSD-3-Clause | https://github.com/pyusb/pyusb |
| X11 helper libraries (xcb-util, libxcb, libxkbcommon) | MIT | Ubuntu 20.04 packages, listed in `packaging/bundled-libs.txt` |
| B612 font | OFL-1.1 | https://github.com/google/fonts/tree/main/ofl/b612 |
| AppImage runtime | MIT | https://github.com/AppImage/type2-runtime |

Qt and libusb are separate, replaceable shared libraries. To use your own
builds, unpack the AppImage with `--appimage-extract`, swap the files under
`usr/lib/python3.12/site-packages`, and start `squashfs-root/AppRun`.
