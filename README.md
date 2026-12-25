<img src="src/solderscope/icon.svg" width="72" align="left" alt="">

# Solderscope

**A Linux app for the USB microscopes that say "Android and iOS only".**

<br clear="left">

Cheap USB microscopes often come with a phone app and nothing else. Plug one into a PC and it does
not even show up as a camera. Solderscope talks to it directly, and adds what you need at the
workbench: a focus gauge, measuring in real units, and comparing a board with a known good one.

![Measuring a chip on the demo board](docs/measure.png)

*All pictures here show the built-in demo board.*

## Install

Paste this in a terminal:

```sh
curl -fsSL https://github.com/Laurids15/solderscope/releases/latest/download/install.sh | sh
```

Then open **Solderscope** from your app menu and plug in the microscope. The first time, click
**Allow access** and type your password. That is all.

You need a 64-bit x86 PC with a Linux desktop from about 2018 or later (glibc 2.28). Python, Qt, and
drivers are not needed. Nothing is installed outside your home folder, except the one USB rule that
**Allow access** adds.

<details>
<summary>Other ways: single file, from source, update, and remove</summary>

**Single file.** Download `Solderscope-x86_64.AppImage` from the
[latest release](https://github.com/Laurids15/solderscope/releases/latest), then:

```sh
chmod +x Solderscope-x86_64.AppImage
./Solderscope-x86_64.AppImage
```

If it complains about FUSE, start it with `APPIMAGE_EXTRACT_AND_RUN=1` in front.

**Run from source.** This is also the way on ARM. It needs Python 3.10 or newer:

```sh
git clone https://github.com/Laurids15/solderscope
cd solderscope
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/solderscope
```

**Update.** Run the install command again.

**Remove.** Your captures are kept.

```sh
curl -fsSL https://github.com/Laurids15/solderscope/releases/latest/download/install.sh | sh -s -- --uninstall
```

</details>

No microscope at hand? Click **Try the demo board**, or run `solderscope --demo`.

## Does it work with my microscope?

Probably, if the box tells you to install **Sup-Anesok** or **Usee Plus**. Plug it in and run `lsusb`:

| USB ID | Name in `lsusb` | Status |
|---|---|---|
| `0329:2022` | Geek szitman supercamera | The driver was tested on a real microscope, firmware 1.00 |
| `2ce3:3828` | Geek szitman supercamera | Same protocol, reported by other projects. Not tested here |

Expect a picture of 640 × 480 at 10 to 20 frames per second, whatever the box says. Some models can
do 1280 × 720, which you can ask for under **Picture**.

If your microscope already works in a webcam app, it is a standard camera and does not need
Solderscope. Wi-Fi microscopes are not supported.

## Use it

### Get it sharp

The ring on these microscopes is the focus. There is no separate zoom: how much you see depends on
the distance. Put the microscope in its stand, pick a distance, and turn the ring slowly.

The **Focus** gauge shows how sharp the picture is compared to the best it has seen. Turn past the
peak, then back until the bar is gold. Press `F` when you move to a new spot, because the gauge
only makes sense for one scene. **Mark what is in focus** (`P`) paints the sharp edges pink.

![The gauge shows that the picture is out of focus](docs/focus.png)

### Measure

1. **Calibrate** (`K`): draw a line over something you know the size of, and type the size. A steel
   ruler is best. You can also pick a common part, such as an 0603 or a 2.54 mm pin header.
2. Pick a tool and draw. You get distance, hole diameter, width × height, and angle, in mm, µm, or
   mil. A magnifier helps you hit the right pixel, and you can drag the ends afterwards.

> [!IMPORTANT]
> A scale only holds while the distance and the focus ring stay where they are. Calibrate again
> after changing either. Save one scale for each setup you use often.

Lens distortion is not corrected, so measure near the middle when it matters.

### Compare boards

Show a good board, click **Use this picture**, and put the next board in the same place. **Line up**
moves the reference into place. It handles sideways movement and a few degrees of rotation, but not
a different distance.

- **Wipe**: drag a line between the two
- **Blend**: one on top of the other
- **Difference**: whatever changed turns red
- **Blink**: flips between them

![A solder bridge shows up in red](docs/compare.png)

### Save and share

**Capture** (`S`, or the button on the microscope if it has one) saves a PNG in
`~/Pictures/Solderscope`. Your measurements are stored inside the file, so you can open it later and
keep editing them. The picture itself stays clean.

- **Ctrl+E** exports a copy with the measurements drawn on it.
- **Ctrl+C** copies that same picture, ready to paste in a chat or a report.
- **Record** (`R`) saves the camera's own images as an AVI file, with no quality loss. VLC and mpv
  play it. For an MP4: `ffmpeg -i scope.avi -pix_fmt yuv420p scope.mp4`

### Keyboard

| Key | Does | Key | Does |
|---|---|---|---|
| `V` | Select and move | `S` | Capture |
| `D` | Distance | `R` | Record, stop |
| `O` | Diameter | `Space` | Freeze |
| `B` | Box | `F` | Reset the focus peak |
| `A` | Angle | `P` | Mark what is in focus |
| `W` | Arrow with a note | `]` | Rotate |
| `T` | Note | `0` / `1` | Fit / actual size |
| `K` | Calibrate | `Ctrl+Z` / `Ctrl+Y` | Undo / redo |
| `Delete` | Delete the selected item | `F11` | Full screen |
| `Ctrl+O` | Open a picture | `F1` | Show all shortcuts |

Scroll to zoom, drag to move around, and hold `Shift` while drawing for straight lines.

## When something is wrong

| You see | Try this |
|---|---|
| **Plug in the microscope**, but it is plugged in | Run `lsusb`. If it is not listed, use another cable or port. Some USB-C microscopes need a USB-A port with an adapter. If it is listed with an ID that is not in the table above, try `solderscope --id 1234:abcd` with your ID. |
| **Allow access** does nothing | Run `solderscope udev-rule \| sudo tee /etc/udev/rules.d/70-solderscope.rules`, then `sudo udevadm control --reload-rules`, and plug the microscope in again. |
| **Sends no picture** | Unplug it, wait two seconds, and plug it in again. |
| **Another program has the microscope** | Close it. A virtual machine can also hold on to USB devices. |
| Sizes are off | Calibrate again. The distance or the focus ring has probably moved. |

Still stuck? [Open an issue](https://github.com/Laurids15/solderscope/issues/new/choose). The form
asks for what is needed to add support for a new model.

## For developers

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/ruff check .
```

The tests need no microscope: the driver runs against a simulated USB device, and the window is
driven with real mouse events.

| File | What is in it |
|---|---|
| `src/solderscope/usbcam.py` | The USB driver. Knows nothing about Qt, so you can reuse it |
| `src/solderscope/source.py` | Finding, streaming, and reconnecting. Also the demo board |
| `src/solderscope/vision.py` | Sharpness, line-up, difference, and colour |
| `src/solderscope/shapes.py` | Measurements, units, and how they are drawn and stored |
| `src/solderscope/viewer.py`, `window.py`, `theme.py` | The window |
| `src/solderscope/recorder.py` | The AVI writer |
| `packaging/build-appimage.sh` | Builds `dist/Solderscope-x86_64.AppImage` |

**Releasing.** Change `__version__` in `src/solderscope/__init__.py`, commit, and push a matching tag
such as `v0.1.0`. GitHub builds the AppImage and runs it on Ubuntu, Debian, Fedora, Arch, and
openSUSE. It is published only if every one of them passes. `solderscope --self-test` runs the same
check on your own PC.

<details>
<summary>The USB protocol</summary>

The microscope has two vendor-specific interfaces. Interface 0 speaks Apple's accessory protocol,
and interface 1 carries the picture. To start:

1. Claim both, and read interface 0 until it is empty.
2. Set interface 1 to alternate setting 1.
3. Write `ff 55 ff 55 ee 10` to endpoint `0x02`.
4. Write `bb aa 05 00 00` to endpoint `0x01`.
5. Read endpoint `0x81`, 1024 bytes at a time.

Each read is one packet:

| Bytes | Meaning |
|---|---|
| 0–1 | `aa bb` |
| 2 | Camera type, 7 or 11 |
| 3–4 | Length of the rest, little-endian |
| 5 | Image number. When it changes, a new JPEG starts |
| 6 | Camera number, for models with two lenses |
| 7 | Flags. Bit 1 is the button |
| 8–11 | Motion sensor, not used |
| 12– | JPEG data |

Bytes after the stated length must be ignored: `0329:2022` sends them again in the next packet.

Devices with firmware 1.11, or with only one interface, send uncompressed YUYV images instead,
started with control requests. That path follows the notes of the projects below and is only tested
against a simulated device.

</details>

## Thanks

The protocol was worked out by others. This project builds on what they published:

- [hbens/geek-szitman-supercamera](https://github.com/hbens/geek-szitman-supercamera), the JPEG protocol
- [Revise-Robotics/supercamera-endoscope](https://github.com/Revise-Robotics/supercamera-endoscope), the YUYV variant
- [jardous/endoviewer](https://github.com/jardous/endoviewer) and [jerometerry/useeplus](https://github.com/jerometerry/useeplus), the 1280 × 720 mode
- [artpej/supercamera-v4l2](https://github.com/artpej/supercamera-v4l2), a kernel driver, if you want the microscope as a normal webcam

Solderscope is not connected to i4Season or the makers of these microscopes.

## License

[MIT](LICENSE). The AppImage also contains Qt and other parts under
[their own licenses](THIRD_PARTY.md).
