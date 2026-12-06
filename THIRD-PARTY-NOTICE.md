# Third-party notices

SPIKE 2 VPX is distributed under the MIT License (see `LICENSE`). It bundles or
downloads third-party components that remain under their own licenses. This file
lists them and the terms that apply when you redistribute the installers,
including the larger **offline** installer that also carries the SPIKE 2 runtime
image.

## SPIKE 2 runtime image (offline installer only)

The offline installer (`SPIKE2-VPX-Offline-Setup-*.exe`) bundles the pinned
runtime image `pad-runtime-full.tar.gz`, imported on the target as the private
`SPIKE2-VPX` WSL 2 distribution. The image is built and published by the
upstream Pinball Asset Decryptor project:

- Upstream project: <https://github.com/davidvanderburgh/pinball-asset-decryptor>
- Runtime build recipe: `tools/runtime/Dockerfile` and
  `.github/workflows/runtime.yml` in that repository.
- Pinned by SHA-256 in `spike2_vpx/runtime.py` (`runtime.IMAGE`); the build
  verifies the bundled bytes against that hash before installing.

The image is redistributed **unmodified** and byte-for-byte as published. It is
assembled from:

- **Ubuntu 24.04** base image, pinned by digest, plus packages installed from a
  snapshot of the Ubuntu archive. Ubuntu and its packages are governed by their
  respective licenses (see <https://ubuntu.com/legal/intellectual-property-policy>
  and the package copyright files inside the image, e.g.
  `/usr/share/doc/*/copyright`).
- The image includes components under their own upstream licenses, including
  QEMU, FFmpeg, BusyBox, CRIU, and GNU toolchain packages. These include GPL
  and LGPL components; the exact notices and package versions are recorded
  inside the image under `/usr/share/doc/*/copyright` and
  `/etc/pad-runtime.packages`.
- The bundled `qemu-arm` binary is QEMU and remains subject to QEMU's license,
  not the PAD project's MIT license. See
  <https://www.qemu.org/docs/master/about/license.html>. `s1hwshim` is built
  from the upstream PAD project's MIT-licensed code.

This notice provides attribution and source-location information; it is **not
itself a written source offer**. Before distributing the offline installer,
confirm and satisfy the corresponding-source requirements for the exact
copyleft binaries in this pinned image. The upstream runtime Dockerfile and
workflow document the build, and the image records installed package versions,
but their presence alone should not be treated as proof that every applicable
source-distribution obligation has been met.

The runtime image contains **no Stern or other manufacturer game content, ROMs,
audio, graphics, or keys.** Game SD-card images and VPX tables are supplied by
the user and are not distributed with either installer.

## Bundled Python runtime (both installers)

The installers embed a standalone CPython interpreter (Python Software
Foundation License) together with these binary wheels:

- `pywin32` — PSF License / Python license terms.
- `olefile` — BSD-style license.
- `pycryptodome` — BSD-2-Clause / public-domain contributions.
- `sounddevice` — MIT License.

The embedded interpreter also includes the standard library and Tcl/Tk
(Tcl/Tk License). Refer to the `LICENSE.txt` and package metadata shipped under
`python\` in the installed application for the full text of each license.

## Native SPIKE 2 LCD plugin (both installers)

`plugin-spike2lcd64.dll` is built from this repository's
`plugins/spike2lcd` sources (MIT License, see `LICENSE`). It is compiled against
the Visual Pinball X plugin SDK headers; Visual Pinball X is a separate project
under its own license (<https://github.com/vpinball/vpinball/blob/master/LICENSE>).

## Visual Pinball X (not bundled)

Visual Pinball X is **not** included. The user installs it separately. It is
licensed independently at
<https://github.com/vpinball/vpinball/blob/master/LICENSE>.

## Trademarks

Product names and trademarks (Stern Pinball, Visual Pinball X, Ubuntu, and
others) belong to their respective owners and are used only to identify
compatible software, hardware, or games. This project is not affiliated with,
endorsed by, or sponsored by any of them.