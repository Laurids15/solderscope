"""The driver against a simulated device with the real descriptors."""

import errno
import random
import struct
from types import SimpleNamespace as NS

import pytest
import usb.core
import usb.util

from solderscope import access, usbcam


class Intf(list):
    def __init__(self, number, alt, eps):
        super().__init__(NS(bEndpointAddress=e, bmAttributes=2) for e in eps)
        self.bInterfaceNumber, self.bAlternateSetting = number, alt


class Device:
    idVendor, idProduct = 0x0329, 0x2022

    def __init__(self, intfs, bcd=0x0100, reads=(), info=b"", fail=None):
        self.intfs, self.bcdDevice, self.reads = intfs, bcd, list(reads)
        self.info, self.fail, self.log = info, fail, []

    def __iter__(self):
        return iter([self.intfs])

    def get_active_configuration(self):
        if self.fail:
            raise usb.core.USBError("no", errno=self.fail)

    def is_kernel_driver_active(self, n):
        return False

    def set_interface_altsetting(self, intf, alt):
        self.log.append(("alt", intf, alt))

    def clear_halt(self, ep):
        self.log.append(("clear", ep))

    def write(self, ep, data, timeout=None):
        self.log.append(("write", ep, bytes(data)))

    def ctrl_transfer(self, kind, req, value, index, data=None, timeout=None):
        self.log.append(("ctrl", kind, req, value))
        return self.info if kind & 0x80 else 0

    def reset(self):
        self.log.append(("reset",))

    def read(self, ep, size, timeout=None):
        if ep != self.data_ep or not self.reads:
            raise usb.core.USBTimeoutError("t")
        assert len(self.reads[0]) <= size
        return self.reads.pop(0)


@pytest.fixture(autouse=True)
def no_libusb(monkeypatch):
    for name in ("claim_interface", "release_interface"):
        monkeypatch.setattr(usb.util, name, lambda d, n, name=name: d.log.append((name, n)))
    monkeypatch.setattr(usb.util, "dispose_resources", lambda d: None)


def jpeg_device(**kw):
    d = Device([Intf(0, 0, [0x82, 0x02]), Intf(1, 0, []), Intf(1, 1, [0x81, 0x01])], **kw)
    d.data_ep = 0x81
    return d


def packets(images, pressed=()):
    out = []
    for fid, img in enumerate(images):
        for o in range(0, len(img), 1012):
            part = img[o:o + 1012]
            head = b"\xaa\xbb\x07" + struct.pack("<H", 7 + len(part))
            tail = b"\xaa\xbb\x07" if len(part) < 900 else b""     # repeated start, as 0329:2022
            out.append(head + bytes([fid, 0, 2 if fid in pressed else 0]) + bytes(4) + part + tail)
    return out


def image(seed, size):
    return b"\xff\xd8" + random.Random(seed).randbytes(size).replace(b"\xff", b"\0") + b"\xff\xd9"


def collect(scope):
    out, buttons = [], []
    while (pkt := scope.read_packet()) is not None:
        frame = scope.assembler.feed(pkt)
        buttons.append(scope.assembler.button)
        if frame:
            out.append(frame)
    return out, buttons


def test_jpeg_stream():
    images = [image(i, 5000 + 700 * i) for i in range(5)]
    dev = jpeg_device(reads=packets(images, pressed=[2])[3:])      # joins mid-image
    scope = usbcam.Microscope(dev)
    got, buttons = collect(scope)
    assert scope.variant == "jpeg"
    assert got == images[1:4]               # half of the first, and the last is unfinished
    assert scope.assembler.bad_frames == 1 and scope.assembler.bad_packets == 0
    assert any(buttons) and not all(buttons)
    scope.close()
    writes = [x[1:] for x in dev.log if x[0] == "write"]
    assert writes == [(2, usbcam.IAP_INIT), (1, usbcam.STREAM_START), (1, usbcam.STREAM_STOP)]
    assert dev.log[-1] == ("reset",)


def test_jpeg_survives_garbage():
    rng = random.Random(1)
    asm = usbcam.JpegAssembler()
    for _ in range(5000):
        asm.feed(b"\xaa\xbb\x07" + rng.randbytes(rng.randrange(60)))
        asm.feed(rng.randbytes(rng.randrange(60)))
    good = image(1, 3000)
    pkts = packets([good, good])
    assert [f for f in map(asm.feed, pkts) if f] == [good]


def test_yuyv_stream():
    info = bytearray(480)
    struct.pack_into("<HH", info, 0x2E, 320, 240)
    images = [random.Random(i).randbytes(320 * 240 * 2) for i in range(3)]
    reads = [bytes(511)]
    for img in images:
        data = img + bytes(511)
        reads += [data[o:o + 16384] for o in range(0, len(data), 16384)]
    dev = Device([Intf(0, 0, [0x81, 0x01]), Intf(1, 0, []), Intf(1, 1, [0x82, 0x02])],
                 bcd=0x0111, reads=reads, info=bytes(info))
    dev.data_ep = 0x82
    scope = usbcam.Microscope(dev)
    assert (scope.variant, scope.size) == ("yuyv", (320, 240))
    assert collect(scope)[0] == images


def test_hd_restarts_stream():
    dev = jpeg_device()
    usbcam.Microscope(dev, hd=True)
    assert [x[3] for x in dev.log if x[0] == "ctrl"] == [0x0100, 0x0200]
    assert [x for x in dev.log if x[0] == "write"][-1][2] == usbcam.STREAM_START


@pytest.mark.parametrize("code, kind", [(errno.EACCES, usbcam.NoAccess), (errno.EIO, None)])
def test_open_errors(code, kind):
    dev = jpeg_device(fail=code)
    if kind:
        with pytest.raises(kind):
            usbcam.Microscope(dev)
    else:                                   # not configured yet: configure and go on
        dev.set_configuration = lambda: dev.log.append(("config",))
        usbcam.Microscope(dev)
        assert ("config",) in dev.log


def test_unknown_layout():
    with pytest.raises(usbcam.CameraError, match="layout"):
        usbcam.Microscope(Device([Intf(0, 0, [])]))


def test_udev_rule_covers_every_id():
    for vid, pid in usbcam.KNOWN_IDS:
        assert f'"{vid:04x}", ATTR{{idProduct}}=="{pid:04x}"' in access.rule_text()
        assert f"idVendor={vid:04x}" in access.script()
