# SPIKE 2 VPX legal notice

## Project and license

SPIKE 2 VPX is an independent interoperability project for playing Stern
SPIKE 2 games on a Windows PC with Visual Pinball X. It builds on David
Vanderburgh's Pinball Asset Decryptor. Product names and trademarks belong to
their respective owners and identify compatible software, hardware, or games.
[Upstream project](https://github.com/davidvanderburgh/pinball-asset-decryptor)

The [MIT License](LICENSE) covers this project's code and documentation.
Visual Pinball X and other third-party components are subject to their own
license terms.
[Visual Pinball license](https://github.com/vpinball/vpinball/blob/master/LICENSE)

## Native engine (UnSpike)

The Windows-native build fetches UnSpike v1.0.0 at commit
`5593939cc09480655f437fb255fef1cc3a5e1734` and applies the project's
patch. UnSpike is Copyright (c) 2026 **mGGk** and is distributed under the
MIT License. The native installer bundles the upstream license notices under
`native-engine/licenses` along with the ANGLE and guest runtime files. The
hardware shim is rebuilt from this project's source; the remaining guest
libraries come from the verified release archive. Debian ARM libraries are
used only for linking and are not distributed. The build uses Dynarmic and
Boost headers.
[UnSpike license](https://github.com/mGGk-fr/unspike-emulator/blob/5593939cc09480655f437fb255fef1cc3a5e1734/LICENSE)

## VPMU ROM builder

The Windows build links the BSD-3-Clause marked ROM builder and helper
sources from [VPMU](https://github.com/VPMUnleashed/vpmu/tree/v1.2.7/src/vpmu-app)
with its zlib, infback9 and LZMA SDK dependencies. The installer includes
the upstream license and third-party notices under licenses/vpmu.
Users install the VPMU emulator and VPX plugin separately.

## Game images and tables

Users supply their own compatible Stern SD-card image and VPX table. The
project distributes the launcher, integration code, and table maps. During
play, the runtime reads the source SD-card image in read-only mode. When you
prepare an original VPX table, the app creates a separate playable copy.

Use files you have the right to use. Share firmware, card images, extracted
game media, or prepared tables only if you have the right to distribute them.
Bundled maps and links in the supported-table
catalog identify compatibility. Check the table author's permissions and any
terms published with the table before sharing a modification.
[Supported VPX tables](Docs/Supported-Tables.md)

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

Table conversion uses [vpmu-patcher 0.2.11](https://github.com/stenou/vpmu-patcher/tree/d3565f577362c0928415173d6b3c98998e706176).
The installer includes the MIT notices in vpmu-patcher/LICENSE and
vpmu-patcher/vpmu_patcher/upstream/LICENSE for the patcher and its PAD modules.

The optional PAD listing data comes from
[Pinball Asset Decryptor](https://github.com/davidvanderburgh/pinball-asset-decryptor/tree/1e24506defc12143936fe81df596ea4a91b594c1/tools/spike2_emu/vpx).
The snapshot catalogs/pad.json contains the source revision and full MIT
notice, copyright 2026 David Vanderburgh. The standalone data ZIP includes
that notice as LICENSE-PAD.txt. Catalog links confer no rights to the
referenced tables, media or firmware.

The offline machine index catalogs/vpmu.json is derived from the pinned
[VPMU ROM builder set tables](https://github.com/VPMUnleashed/vpmu/tree/1304c574d14edf2b2f2f425d73b035447eba3e4b/src/vpmu-app/rombuild).
It includes release names, set identifiers and file metadata. The installer
carries VPMU's license and notices in licenses/vpmu. No ROMs are included.
