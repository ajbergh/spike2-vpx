# SPIKE 2 VPX legal notice

## Project and license

SPIKE 2 VPX is an independent interoperability project for playing Stern
games on a Windows PC with Visual Pinball X. It is a fork of David
Vanderburgh's Pinball Asset Decryptor, and builds on it. The VPX file and
display code in `spike2_vpx/vpx.py`, `spike2_vpx/vpxfile.py`,
`spike2_vpx/vpxole.py` and the backglass placement in `spike2_vpx/cabinet.py` derives from that project, under the MIT License,
Copyright (c) 2026 David Vanderburgh. Product names and trademarks belong to
their respective owners and identify compatible software, hardware, or games.
[Upstream project](https://github.com/davidvanderburgh/pinball-asset-decryptor)

The [MIT License](LICENSE) covers this project's code and documentation.
Visual Pinball X and other third-party components are subject to their own
license terms.
[Visual Pinball license](https://github.com/vpinball/vpinball/blob/master/LICENSE)

## VPMU ROM builder

The Windows build links the BSD-3-Clause marked ROM builder and helper
sources from [VPMU](https://github.com/VPMUnleashed/vpmu/tree/v1.4.5/src/vpmu-app)
with its zlib, infback9, LZMA SDK and zstd dependencies. The installer includes
the upstream license and third-party notices under licenses/vpmu.
The VPMU emulator and VPX plugin are not part of the installer. Users install
them separately or download them from VPMU's releases through the app.

The installer includes the cabinet strip plugin (`tools/vpmu/lights`). Its
color math follows
[Pinball Asset Decryptor](https://github.com/davidvanderburgh/pinball-asset-decryptor)
(MIT, Copyright (c) 2026 David Vanderburgh). It builds against the Visual
Pinball X plugin headers carried in the pinned VPMU source, which are licensed
GPLv3 or later, so the built plugin is distributed under those terms.

The installer also bundles Python with Tcl/Tk (with its license file), pywin32,
olefile and NumPy, each under its own license terms. NumPy is distributed under
the BSD-3-Clause license; its license file is included in the installed package.

The optional Auto POV geometry fitting uses the solver modules in
`spike2_vpx/pov_fit` and requires a user-supplied `vpxtool.exe`. Auto POV
reads the selected table and VPX profile, and changes a table's `.ini` POV
settings only when the user runs the Auto POV action.

## Game images and tables

Users supply their own game software and VPMU table. The project distributes
the launcher, integration code and offline catalogs. It builds a ROM set from
the user's game software and leaves the source file unchanged.

Use files you have the right to use. Share firmware, card images, ROM sets,
extracted game media or tables only if you have the right to distribute them.
Links in the catalogs help identify releases. Check the table author's
permissions and any terms published with a table before sharing a modification
or a patch.
[Supported tables](Docs/Supported-Tables.md)

## Manufacturer terms and applicable law

Stern publishes an end-user license agreement with its game code. Its terms
restrict copying, modification, reverse engineering, sharing, and
circumvention of access controls. Read the terms that apply to the software
and content you use.
[Stern game code and EULA](https://www.sternpinball.com/support/game-code/)

In the United States, 17 U.S.C. § 1201 restricts circumvention of certain
access controls. It includes a conditional exception for reverse engineering
for interoperability. Whether that exception applies depends on the facts.
Copyright law, access-control law, and license terms may apply separately.
Requirements vary by jurisdiction.
[17 U.S.C. § 1201](https://uscode.house.gov/us/usc/119-118/t17/s1201/)

## Warranty

The [MIT License](LICENSE) contains the project's warranty disclaimer and
limitation of liability. Back up any files and saved games you want to keep
before replacing or uninstalling the runtime.
[Uninstall and data retention](Docs/User-Guide.md#uninstall)

This notice was informed by the
[upstream PAD legal guide](https://github.com/davidvanderburgh/pinball-asset-decryptor/blob/main/docs/guide/legal.md).

The offline machine index catalogs/vpmu.json is derived from the pinned
[VPMU ROM builder set tables](https://github.com/VPMUnleashed/vpmu/tree/667c25b39b197d48b6d7c204a04bf85a6df9487b/src/vpmu-app/rombuild).
It includes release names, set identifiers and file metadata. The installer
carries VPMU's license and notices in licenses/vpmu. No ROMs are included.
