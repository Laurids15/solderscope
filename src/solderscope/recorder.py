"""Writes Motion JPEG AVI files without re-encoding the camera's images."""

import struct
import time

MAX_BYTES = 1_900_000_000      # plain AVI breaks at 2 GB


class AviRecorder:
    def __init__(self, path, width, height):
        self.path, self.width, self.height = path, width, height
        self.index = []
        self.largest = 0
        self.t_first = self.t_last = None
        self.file = open(path, "wb")
        self.file.write(self._header(12.0, 0))
        self.movi = self.file.tell() - 4
        self.pos = self.file.tell()

    @property
    def seconds(self):
        return self.t_last - self.t_first if self.index else 0.0

    @property
    def full(self):
        return self.pos > MAX_BYTES

    def add(self, jpeg, now=None):
        now = time.monotonic() if now is None else now
        if self.t_first is None:
            self.t_first = now
        self.t_last = now
        self.index.append((self.pos - self.movi, len(jpeg)))
        self.largest = max(self.largest, len(jpeg))
        data = b"00dc" + struct.pack("<I", len(jpeg)) + jpeg + b"\0" * (len(jpeg) & 1)
        self.file.write(data)
        self.pos += len(data)

    def close(self):
        n = len(self.index)
        fps = (n - 1) / self.seconds if n > 1 and self.seconds > 0 else 12.0
        idx = b"".join(b"00dc" + struct.pack("<III", 0x10, off, size)
                       for off, size in self.index)
        self.file.write(b"idx1" + struct.pack("<I", len(idx)) + idx)
        end = self.file.tell()
        self.file.seek(0)
        self.file.write(self._header(fps, n, riff=end - 8, movi=self.pos - self.movi))
        self.file.close()

    def _header(self, fps, frames, riff=0, movi=4):
        w, h = self.width, self.height
        rate = max(1, round(fps * 1000))
        avih = struct.pack("<14I", round(1e6 / fps), int(self.largest * fps), 0, 0x10,
                           frames, 0, 1, self.largest, w, h, 0, 0, 0, 0)
        strh = struct.pack("<4s4sIHHIIIIIIII4H", b"vids", b"MJPG", 0, 0, 0, 0, 1000, rate,
                           0, frames, self.largest, 0xFFFFFFFF, 0, 0, 0, w, h)
        strf = struct.pack("<IiiHH4sIiiII", 40, w, h, 1, 24, b"MJPG", w * h * 3, 0, 0, 0, 0)

        def chunk(tag, body):
            return tag + struct.pack("<I", len(body)) + body

        strl = chunk(b"LIST", b"strl" + chunk(b"strh", strh) + chunk(b"strf", strf))
        hdrl = chunk(b"LIST", b"hdrl" + chunk(b"avih", avih) + strl)
        return (b"RIFF" + struct.pack("<I", riff) + b"AVI " + hdrl
                + b"LIST" + struct.pack("<I", movi) + b"movi")
