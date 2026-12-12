# Supported VPX tables

Use the VPX release listed for your Stern SD-card edition. Some download
pages default to a newer release, so check their version history. The app's
**Supported Tables** tab lists the releases targeted by the
[bundled VPX maps](../tools/spike2_emu/vpx).

For VPX 10.8, use a table copy that opens in 10.8. Table copies made for the
`spike2lcd` flasher require VPX 10.9 BGFX for in-table LCD output. VPX 10.8
shows the Stern LCD in a separate window.

The app's **Supported Tables** tab shows each mapped release's status on
**10.8 DirectX 9**, **10.8 OpenGL**, and **10.9 BGFX**. **Verified** indicates
that the release ran with the listed player within the scope of its test.
Select the row to see any build or scope notes. **Untested** releases can
still be prepared and played. **Incompatible** releases require a different
player or table release. The app checks the selected player each time it
prepares or runs a table, including when launched from an exported script.

After testing an **Untested** release, select it in **Supported Tables** and
click **Mark working** or **Mark not working**. The controls show the VPX
build currently selected in **Setup**. The app saves the result in this
Windows user's settings for that map revision and exact VPX build. Use
**Clear result** to return the entry to **Untested**. Local results are
separate from published map compatibility, so you can relaunch to retest.

The **Expression lighting** column shows outputs documented in at least one
build of that title. Support can vary by SD-card edition and software version.
**Unverified** means the project has no confirmed lighting result for that
entry. The DOF integration uses blade or speaker data for the two side strips.
[Device-table lighting survey](../tools/spike2_emu/cablights.py)

The **Tested card builds** column covers Windows-native play. Other code
revisions of a listed title can be tried and are labeled **Untested card
build** until a native run has been recorded. [Native test catalog](../tools/spike2_emu/vpx/native-tested-builds.json)

| Stern game | SD-card edition | VPX release | Expression lighting | Tested card builds |
| --- | --- | --- | --- | --- |
| Aerosmith | Pro | [Aerosmith Pro Sterntribute 2017 v1.02zip with VR](https://vpuniverse.com/files/file/13403-aerosmith-pro-sterntribute-2017-v102zip-with-vr/) | Unverified | Pending |
| Batman ’66 | Batman ’66 (`batman`) | [Batman 66 1.1.0](https://vpuniverse.com/files/file/6868-batman-66-stern-tribute/) | Unverified | Pending |
| The Beatles | The Beatles (`beatles`) | [The Beatles 1.0.0 on VPUniverse](https://vpuniverse.com/files/file/27903-the-beatles/) (patch targets v007). SPIKE 2 VPX updates existing prepared copies at launch to pass the player window handle required during VPX 10.8 startup. | Unverified | Pending |
| Black Knight: Sword of Rage | LE | [Black Knight Sword Of Rage LE](https://vpuniverse.com/files/file/32118-black-knight-sword-of-rage-stern-2019/) | Unverified | Pending |
| Deadpool | Pro | [JP’s Deadpool 7.0.1, 7.0.0, or 6.1.0](https://www.vpforums.org/index.php?app=downloads&showfile=15967) or [Deadpool v610 nfozzy Color Rush 1.0.0](https://vpuniverse.com/files/file/28212-deadpool-v610-nfozzy-color-rush/) | Topper | Pending |
| Dungeons & Dragons: The Tyrant’s Eye | LE (`dungeons_and_dragons_le`) | Private fan work in progress (no public release yet; see the note below) | Unverified | Pending |
| Foo Fighters | Pro, LE | [JP’s Foo Fighters 0.5.0](https://www.vpforums.org/index.php?app=downloads&showfile=19519) | Speakers | Pending |
| Godzilla | LE | [Godzilla Limited Edition v2.6](https://vpuniverse.com/files/file/8449-godzilla-limited-edition/) or [Godzilla 70th Anniversary Premium (v3.1 nFozzy 70th B&W)](https://vpuniverse.com/files/file/26391-godzilla-70th-anniversary-premium/) | Topper | LE 1.16.0 on Godzilla Limited Edition v2.6 (VPX 10.9.0.7122) |
| Guardians of the Galaxy | Pro, LE | [Guardians of the Galaxy 2.1.1](https://vpuniverse.com/files/file/6127-guardians-of-the-galaxy/) | Unverified | Pending |
| Iron Maiden: Legacy of the Beast | LE | [Iron Maiden (Original 2022) VPW 1.0.12](https://vpuniverse.com/files/file/12603-iron-maiden-legacy-of-the-beast-original-2022-vpw/) | Unverified | Pending |
| James Bond 007 | Pro, LE | [BOND for Visual Pinball X 4.3](https://vpuniverse.com/files/file/11827-bond-60-th/) | Unverified | Pending |
| JAWS | LE | [JAWS 50th Anniversary 3.2](https://vpuniverse.com/files/file/25943-jaws_50th_anniversary/) | Unverified | Pending |
| John Wick | Pro, LE | [John Wick 3.0](https://vpuniverse.com/files/file/32204-john-wick-legend/) | Blades | Pending |
| Jurassic Park | Pro, LE | [Jurassic Park Pro Le 4.02](https://vpuniverse.com/files/file/20502-jurassic-park-pro-le/) or [Jurassic Park 30TH LE Tribute 2.0](https://vpuniverse.com/files/file/20485-jurassic-park-30th-le-stern-2023-tribute/) | Unverified | Pending |
| The Mandalorian | LE (`mando_le`) | [The Mandalorian by marty02 and JP Salas](https://vpuniverse.com/files/file/16087-the-mandalorian/) (listing version 3.0, map targets script v4.0) | Unverified | Pending |
| Metallica Remastered | SPIKE 2 (`metallica_spike`) | [Metallica Premium Monsters VPW 2.0.2](https://vpuniverse.com/files/file/6058-metallica-premium-monsters-stern-2013-vpw-mod/) | Blades | Pending |
| The Munsters | Pro | [Munsters (Original 2020) 1.05](https://vpuniverse.com/files/file/10068-munsters-original-2020-105vpx/) or [The Munsters Pro MOD 1.0.0](https://vpuniverse.com/files/file/33195-the-munsters-prooriginal-2020-mod/) | Unverified | Pending |
| Rush | LE | [Rush LE Tribute 2.0.2](https://vpuniverse.com/files/file/32514-rush-le-tribute-20/) | Blades, speakers | Pending |
| Star Wars (2017) | Pro | Llyrric’s Stern-layout build dated July 13, 2025. [Author’s beta thread](https://vpuniverse.com/forums/topic/6988-star-wars-2017-stern-inspired/page/2/) | Topper | Pending |
| Teenage Mutant Ninja Turtles | Pro | [Teenage Mutant Ninja Turtles (Stern–Data East mash-up) v2.86d](https://vpuniverse.com/files/file/22296-teenage-mutant-ninja-turtles-stern-data-east-remix-v286-table/) | Unverified | Pending |
| Teenage Mutant Ninja Turtles | LE (`turtles_le_glider`) | [Teenage Mutant Ninja Turtles LE with Glider](https://drive.google.com/drive/folders/17p9HrFV7oylfsAd0utpbHML8y8a1g2EO) (put the author's `Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx` and Bigus / Cheese3075's v2.86d download in the same folder, then select the v2.86d table; a table already patched as `Teenage Mutant Ninja Turtles with Glider (PAD).vpx` keeps that name and is patched again in place) | Unverified | Pending |

Use a Deadpool Pro SD-card image for the Color Rush mod.
JP Salas's 7.0.1 download may appear as 7.0.0 after import because its script
declares that version. The updated Hell House eject applies to both downloads
and 6.1.0 when you prepare a fresh copy from the original table.

The Mandalorian LE map is bundled starting in `0.5.1`. The map author used
Stern's LE card image version `1.45.0` and `The Mandalorian.vpx` with script
v4.0. [Prepare The Mandalorian LE](User-Guide.md#prepare-the-mandalorian-le)

The Dungeons & Dragons LE map is a work in progress. It targets a fan table that
loads the kit's controller itself, so the table needs no script patch and the map
has no patcher; it is not listed in the app's Tables tab. The map covers the
coils, lamps, trough switches and stepper positions (`GetMech`). It is bundled
so such a table can run, not as a supported public release.

For the Dungeons & Dragons LE card build affected by a Windows startup crash,
the launcher uses the SD card's derived node identities and skips the live
firmware scan. The launcher matches the game and executable hash to apply
this automatically, and restricts `swstruct` switch-table globals to ELFs with
writable segments of 64 MiB or larger so D&D LE uses the shim's switch finder.

## SPIKE 2 games with no known public VPX table

As of November 24, 2026, these titles had no public VPX table located for
their Stern playfield. The Home Edition games have their own layouts.
[SPIKE 2 game list](https://www.pinwiki.com/wiki/index.php/Stern_SPIKE%E2%84%A2_System_Repair#SPIKE_2)

- Avengers: Infinity Quest
- Heavy Metal
- Jurassic Park Home Edition
- King Kong: Myth of Terror Island
- Led Zeppelin ([a same-theme VPX original exists](https://vpuniverse.com/files/file/5940-led-zeppelin-pinball/))
- Star Wars Home Edition (2019)
- The Uncanny X-Men
- Venom

Public VPX projects also exist for the following titles. This project has no
bundled maps for those releases.

- Elvira’s House of Horrors ([Elvira VPX mash-up](https://vpuniverse.com/files/file/26714-elvira-mash-up-blood-red-kiss-edition/))
- Stranger Things ([community VPX release](https://vpuniverse.com/files/file/25396-stranger-things/))

[Back to the user guide](User-Guide.md#prepare-and-play)
