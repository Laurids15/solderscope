"""Userspace USB driver for i4Season / "supercamera" microscopes.

These are the microscopes and endoscopes sold with phone apps such as
Sup-Anesok and Usee Plus. They are not UVC cameras, so the kernel never gives
them a /dev/video node. The README describes the wire format.
"""

import errno
import struct
import time

import usb.core
import usb.util

KNOWN_IDS = [(0x0329, 0x2022), (0x2CE3, 0x3828)]

IAP_INIT = bytes.fromhex("ff55ff55ee10")
STREAM_START = bytes.fromhex("bbaa050000")
STREAM_STOP = bytes.fromhex("bbaa060000")


class CameraError(Exception):
    """The camera is present but cannot be used."""


class NoAccess(CameraError):
    """The user may not open the USB device (missing udev rule)."""


class Busy(CameraError):
    """Another program has claimed the camera."""


def backend():
    """Prefer the libusb shipped with the libusb-package wheel."""
    try:
        import libusb_package
        found = libusb_package.get_libusb1_backend()
        if found is not None:
            return found
    except (ImportError, OSError):
        pass
    import usb.backend.libusb1
    return usb.backend.libusb1.get_backend()


_backend = None


def find_device(ids=None):
    global _backend
    if _backend is None:
        _backend = backend()
        if _backend is None:
            raise CameraError("libusb is missing. Install the libusb 1.0 package.")
    for vid, pid in ids or KNOWN_IDS:
        dev = usb.core.find(idVendor=vid, idProduct=pid, backend=_backend)
        if dev is not None:
            return dev
    return None


# ------------------------------------------------------------------ parsing

class JpegAssembler:
    """Turns bulk packets into complete JPEG images."""

    def __init__(self):
        self.buf = bytearray()
        self.fid = None
        self.button = False
        self.bad_packets = 0
        self.bad_frames = 0

    def feed(self, pkt):
        """Take one packet. Returns a finished JPEG, or None."""
        if len(pkt) < 12 or pkt[0] != 0xAA or pkt[1] != 0xBB or pkt[2] not in (7, 11):
            self.bad_packets += 1
            return None
        length = pkt[3] | pkt[4] << 8
        if length < 7 or 5 + length > len(pkt):
            self.bad_packets += 1
            return None

        fid = pkt[5]
        self.button = bool(pkt[7] & 0x02)
        # Bytes after 5 + length are ignored: 0329:2022 sends them again.
        data = pkt[12:5 + length]

        done = None
        if fid != self.fid:
            if self.buf:
                done = self._finish()
            self.buf = bytearray()
            self.fid = fid
        self.buf += data
        return done

    def _finish(self):
        end = self.buf.rfind(b"\xff\xd9")
        if self.buf[:2] == b"\xff\xd8" and end > 0:
            return bytes(self.buf[:end + 2])
        self.bad_frames += 1    # normal for the first, half-received image
        return None


class YuyvAssembler:
    """Raw YUYV images, separated by a 511 byte header (a short packet)."""

    def __init__(self, frame_size):
        self.frame_size = frame_size
        self.buf = bytearray()
        self.button = False
        self.bad_packets = 0
        self.bad_frames = 0

    def feed(self, chunk):
        rest = len(chunk) % 512
        if rest == 511:
            self.buf += chunk[:len(chunk) - 511]
            frame = bytes(self.buf) if len(self.buf) == self.frame_size else None
            if self.buf and frame is None:
                self.bad_frames += 1
            self.buf = bytearray()
            return frame
        if rest:
            self.bad_packets += 1
            self.buf = bytearray()
            return None
        self.buf += chunk
        if len(self.buf) > self.frame_size:
            self.bad_frames += 1
            self.buf = bytearray()
        return None


# ------------------------------------------------------------------- device

def _bulk_endpoints(intf):
    ep_in = ep_out = None
    for ep in intf:
        if usb.util.endpoint_type(ep.bmAttributes) != usb.util.ENDPOINT_TYPE_BULK:
            continue
        if ep.bEndpointAddress & 0x80:
            ep_in = ep_in or ep.bEndpointAddress
        else:
            ep_out = ep_out or ep.bEndpointAddress
    return ep_in, ep_out


class Microscope:
    """An open, streaming microscope."""

    def __init__(self, dev, hd=False):
        self.dev = dev
        self.claimed = []
        self.size = None            # only known up front for YUYV
        self.notes = []
        self.detect()
        try:
            self._claim()
            if self.variant == "jpeg":
                self._start_jpeg(hd)
            else:
                self._start_yuyv()
        except usb.core.USBError as e:
            self.close()
            if e.errno == errno.EACCES:
                raise NoAccess("No permission to open the USB device.") from e
            if e.errno == errno.EBUSY:
                raise Busy("Another program is using the microscope.") from e
            raise CameraError(f"USB error while starting: {e}") from e

    def detect(self):
        intfs = [i for cfg in self.dev for i in cfg]
        numbers = {i.bInterfaceNumber for i in intfs}
        self.data_if = 1 if 1 in numbers else 0
        self.variant = None
        for intf in intfs:
            if intf.bInterfaceNumber == self.data_if:
                ep_in, ep_out = _bulk_endpoints(intf)
                if ep_in:
                    self.ep_in, self.ep_out = ep_in, ep_out
                    self.alt = intf.bAlternateSetting
                    break
        else:
            raise CameraError("This microscope has a USB layout Solderscope does not know.")

        # Firmware 1.11, and devices with one interface, send raw YUYV.
        if self.data_if == 1 and self.dev.bcdDevice != 0x0111:
            iap = next((i for i in intfs if i.bInterfaceNumber == 0), None)
            self.iap_in, self.iap_out = _bulk_endpoints(iap) if iap is not None else (None, None)
            if not (self.ep_out and self.iap_in and self.iap_out):
                raise CameraError("This microscope has a USB layout Solderscope does not know.")
            self.variant = "jpeg"
        else:
            self.variant = "yuyv"

    def _claim(self):
        try:
            self.dev.get_active_configuration()
        except usb.core.USBError as e:
            if e.errno == errno.EACCES:
                raise
            self.dev.set_configuration()
        for n in ([0, 1] if self.variant == "jpeg" else [self.data_if]):
            if self.dev.is_kernel_driver_active(n):
                self.dev.detach_kernel_driver(n)
            usb.util.claim_interface(self.dev, n)
            self.claimed.append(n)

    def _start_jpeg(self, hd):
        for _ in range(30):                     # drain stale iAP messages
            try:
                self.dev.read(self.iap_in, 512, timeout=100)
            except usb.core.USBError:
                break
        self.dev.set_interface_altsetting(self.data_if, self.alt)
        self.dev.clear_halt(self.ep_out)
        self.dev.write(self.iap_out, IAP_INIT, timeout=1000)
        self.dev.write(self.ep_out, STREAM_START, timeout=1000)
        if hd:
            time.sleep(0.3)
            self._negotiate_hd()
        self.assembler = JpegAssembler()
        self.read_size = 1024                   # one protocol packet per read

    def _negotiate_hd(self):
        """UVC-like PROBE/COMMIT: format 2 (MJPEG), frame 3 (1280x720)."""
        self.dev.write(self.ep_out, STREAM_STOP, timeout=1000)
        self.dev.set_interface_altsetting(self.data_if, 0)
        self.dev.set_interface_altsetting(self.data_if, self.alt)
        req = bytearray(26)
        req[2], req[3] = 2, 3
        req[4:8] = struct.pack("<I", 10_000_000 // 30)
        try:
            for selector in (0x0100, 0x0200):
                self.dev.ctrl_transfer(0x21, 0x01, selector, 1, req, timeout=1000)
        except usb.core.USBError as e:
            self.notes.append(f"1280×720 refused: {e}")
        self.dev.write(self.ep_out, STREAM_START, timeout=1000)

    def _start_yuyv(self):
        if self.alt:
            self.dev.set_interface_altsetting(self.data_if, self.alt)
        w, h = 320, 240
        try:
            info = bytes(self.dev.ctrl_transfer(0xA0, 0, 5, 0, 512, timeout=1000))
            if info[:2] == b"\xcc\xbb":
                info = info[6:]
            iw, ih = struct.unpack_from("<HH", info, 0x2E)
            if 0 < iw <= 4096 and 0 < ih <= 4096 and iw % 2 == 0:
                w, h = iw, ih
        except (usb.core.USBError, struct.error):
            self.notes.append("Image size unknown, assuming 320×240")
        self.size = (w, h)
        self.dev.ctrl_transfer(0x20, 1, 5, 0, bytes(64), timeout=1000)
        self.assembler = YuyvAssembler(w * h * 2)
        self.read_size = 16384

    def read_packet(self, timeout=500):
        """One bulk read. None on timeout."""
        try:
            return bytes(self.dev.read(self.ep_in, self.read_size, timeout=timeout))
        except usb.core.USBTimeoutError:
            return None

    def close(self):
        def quiet(fn, *args, **kw):
            try:
                fn(*args, **kw)
            except (usb.core.USBError, NotImplementedError):
                pass
        if self.claimed:
            if self.variant == "jpeg":
                quiet(self.dev.write, self.ep_out, STREAM_STOP, timeout=300)
            else:
                quiet(self.dev.ctrl_transfer, 0x20, 2, 5, 0, None, timeout=300)
            if self.alt:
                quiet(self.dev.set_interface_altsetting, self.data_if, 0)
            for n in self.claimed:
                quiet(usb.util.release_interface, self.dev, n)
            self.claimed = []
            if self.variant == "jpeg":
                quiet(self.dev.reset)           # or the next start may fail
        quiet(usb.util.dispose_resources, self.dev)
