"""Command line and start-up."""

import argparse
import struct
import sys
import tempfile
import time

from . import __version__


def parse_id(text):
    try:
        vid, pid = (int(x, 16) for x in text.split(":"))
        return vid, pid
    except ValueError:
        raise argparse.ArgumentTypeError("write it like 2ce3:3828") from None


def cmd_info(args):
    """Describe the microscope, for bug reports."""
    import usb.core
    import usb.util

    from . import usbcam
    dev = usbcam.find_device(args.id)
    if dev is None:
        sys.exit("No microscope found. Known USB IDs: "
                 + ", ".join(f"{v:04x}:{p:04x}" for v, p in usbcam.KNOWN_IDS))
    print(f"USB ID {dev.idVendor:04x}:{dev.idProduct:04x}, firmware "
          f"{dev.bcdDevice >> 8:x}.{dev.bcdDevice & 0xff:02x}")
    for label, index in (("Maker", dev.iManufacturer), ("Product", dev.iProduct)):
        try:
            print(f"{label}: {usb.util.get_string(dev, index)}")
        except (usb.core.USBError, ValueError):
            print(f"{label}: no permission to read")
    for cfg in dev:
        for i in cfg:
            eps = " ".join(f"{e.bEndpointAddress:#04x}" for e in i) or "none"
            print(f"  interface {i.bInterfaceNumber} alt {i.bAlternateSetting}: class "
                  f"{i.bInterfaceClass:#04x}/{i.bInterfaceSubClass:#04x}/"
                  f"{i.bInterfaceProtocol:#04x}, endpoints {eps}")
    probe = usbcam.Microscope.__new__(usbcam.Microscope)
    probe.dev = dev
    probe.detect()
    print(f"Protocol: {probe.variant}")


def cmd_dump(args):
    """Save raw USB data. Per read: u32 length (little-endian), then the bytes."""
    from . import usbcam
    dev = usbcam.find_device(args.id)
    if dev is None:
        sys.exit("No microscope found.")
    scope = usbcam.Microscope(dev, hd=args.hd)
    end, n, total = time.monotonic() + args.seconds, 0, 0
    try:
        with open(args.file, "wb") as f:
            while time.monotonic() < end:
                pkt = scope.read_packet()
                if pkt:
                    f.write(struct.pack("<I", len(pkt)) + pkt)
                    n, total = n + 1, total + len(pkt)
    finally:
        scope.close()
    print(f"Saved {n} packets ({total} bytes) to {args.file}")


def cmd_udev_rule(_):
    from . import access
    print(access.rule_text(), end="")


def open_window(demo=False, ids=None, hd=None, folder=None):
    from .source import DemoSource, UsbSource
    from .window import Window
    if demo:
        source = DemoSource()
    else:
        from PySide6.QtCore import QSettings
        if hd is None:
            hd = QSettings().value("hd", False, type=bool)
        source = UsbSource(ids, hd)
    win = Window(source, folder)
    win.show()
    source.start()
    return win


def cmd_gui(args):
    from PySide6.QtWidgets import QApplication

    from . import theme
    QApplication.setOrganizationName("solderscope")
    QApplication.setApplicationName("solderscope")
    QApplication.setApplicationVersion(__version__)
    QApplication.setDesktopFileName("solderscope")
    app = QApplication(sys.argv[:1])
    theme.apply(app)
    if args.self_test:
        from .selftest import run
        with tempfile.TemporaryDirectory() as tmp:
            sys.exit(run(app, tmp))
    app.main_window = open_window(args.demo, args.id and [args.id], args.hd or None)
    sys.exit(app.exec())


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--id", type=parse_id, metavar="VID:PID",
                        help="use this USB ID instead of the known ones")
    common.add_argument("--hd", action="store_true", help="ask for 1280x720")
    p = argparse.ArgumentParser(prog="solderscope", parents=[common],
                                description="USB microscope app for electronics work.")
    p.add_argument("--demo", action="store_true", help="run without a microscope")
    p.add_argument("--self-test", action="store_true", help="check that this build works")
    p.add_argument("--version", action="version", version=f"Solderscope {__version__}")
    p.set_defaults(fn=cmd_gui)
    sub = p.add_subparsers()
    s = sub.add_parser("info", parents=[common], help="describe the connected microscope")
    s.set_defaults(fn=cmd_info)
    s = sub.add_parser("dump", parents=[common], help="save raw USB data for a bug report")
    s.add_argument("file")
    s.add_argument("--seconds", type=float, default=5)
    s.set_defaults(fn=cmd_dump)
    s = sub.add_parser("udev-rule", help="print the udev rule that gives access")
    s.set_defaults(fn=cmd_udev_rule)
    args = p.parse_args()

    if args.fn is cmd_gui:
        return cmd_gui(args)
    import usb.core

    from .usbcam import CameraError
    try:
        args.fn(args)
    except (CameraError, usb.core.USBError) as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        pass
