# Supported tables and ROM sets

SPIKE 2 VPX plays a **ready-made VPMU table** paired with the matching ROM set.
It does not bundle tables or convert original ones. A table is usable when its
script loads the game through VPMU and names a set your game software builds.

## Find a matching table

1. Find your game, edition and code version below, or in the app's
   **Supported Tables** tab.
2. Get a VPMU table for that exact set from its author. A table Pinball Asset
   Decryptor already converted to VPMU also works. If an author publishes a
   VPMU conversion as a patch, apply it with the author's tool to the exact
   original release it names. SPIKE 2 VPX does not apply patches.
3. [Pair it](User-Guide.md#prepare-and-play). The app checks the table's script
   against your ROM set.

A listing in either place means the set is known. It does not mean a table has
been published or tested for it.

At startup, and after the player or VPMU plugin changes, the app also asks the
installed `vpmu64.dll` for the sets it supports. New sets reported by a newer
VPMU are added to **Supported Tables** and to the app's ROM handling without
waiting for a new SPIKE 2 VPX build. The query result is cached by the plugin
file's SHA-256; bundled catalog entries and `catalogs/vpmu.json` remain the
offline fallback.

## Stern SPIKE 2 ROM sets

These come from the offline catalog (`catalogs/vpmu.json`), derived from the
pinned VPMU ROM builder.

| Game | ROM sets |
| --- | --- |
| Aerosmith | Pro `aero_115`, `aero_116`; LE `aero_115h`, `aero_116h` |
| Avengers: Infinity Quest | Pro `aiq_112`; LE `aiq_110h`, `aiq_112h` |
| Batman 66 | LE `bm66_113h`, `bm66_114h`; SLE `bm66_114s` |
| The Beatles | `beatles_128h`, `beatles_129h` |
| Black Knight: Sword of Rage | Pro `bksor_119`; LE `bksor_119h` |
| Deadpool | Pro `dpool_116`; LE `dpool_116h` |
| Dungeons & Dragons | Pro `dnd_111`; LE `dnd_101h`, `dnd_110h`, `dnd_111h` |
| Elvira's House of Horrors | LE `ehoh_113h` |
| Foo Fighters | Pro `ff_104`, `ff_105`, `ff_106`; LE `ff_104h`, `ff_105h`, `ff_106h` |
| Godzilla | Pro `godzilla_116`, `godzilla_117`; LE `godzilla_114h`, `godzilla_115h`, `godzilla_116h`, `godzilla_117h` |
| Guardians of the Galaxy | Pro `gotg_115`; LE `gotg_115h` |
| Iron Maiden: Legacy of the Beast | Pro `iron_118`; LE `iron_117h`, `iron_118h` |
| James Bond 007 | Pro `jb007_106`; LE `jb007_106h`; 60th Anniversary LE `jb60_111h` |
| JAWS | Pro `jaws_102`; LE `jaws_102h` |
| John Wick | Pro `jw_102`; LE `jw_102h` |
| Beastie Boys (Iron Maiden: Legacy of the Beast 1.16.0 unofficial MOD) | Pro `beastie_116`; LE `beastie_116h` |
| Jurassic Park | Pro `jpark_116`; LE `jpark_116h`, `jpark_116hc` (director's cut MOD), `jpark_115hc` (custom assets MOD); Home Edition `jpark_105e` |
| King Kong: Myth of Terror Island | Pro `kkong_101`, `kkong_103`; LE `kkong_097h`, `kkong_100h`, `kkong_101h`, `kkong_103h` |
| Led Zeppelin | Pro `lz_122`; LE `lz_122h` |
| The Mandalorian | Pro `mando_145`; LE `mando_145h` |
| Metallica Remastered | LE `mtlr_104h`, `mtlr_105h` |
| The Munsters | Pro `munsters_128`; LE `munsters_128h` |
| Rush | Pro `rush_119`; LE `rush_119h` |
| Star Wars | Pro `swars_131`; LE `swars_131h`; Home Edition `swars_110e` |
| Stranger Things | Pro `stp_113`; LE `stle_112h`, `stle_113h` |
| Teenage Mutant Ninja Turtles | Pro `tmnt_159`; LE `tmnt_159h` |
| The Uncanny X-Men | Pro `uxm_098`, `uxm_098c` (Animated Series MOD); LE `uxm_098h`, `uxm_098hc` (Animated Series MOD) |
| Venom | Pro `venom_107`; LE `venom_107h` |

## Chicago Gaming and Pedretti Gaming

| Game | ROM set | Table script |
| --- | --- | --- |
| Attack From Mars | `afmr_100` | `WPC.vbs` |
| Cactus Canyon | `ccr_115`, `ccr_117` | `WPC.vbs` |
| Medieval Madness | `mmr_300` | `WPC.vbs` |
| Monster Bash | `mbr_103` | `WPC.vbs` |
| Pulp Fiction | `pulpf_102`, `pulpf_104` | `cgc.vbs` |
| FunHouse 2.0: Rudy's Nightmare | `fh2_11` | `WPC.vbs` |
| Tales of the Arabian Nights (Pedretti remake) | `totanr_0992` | `WPC.vbs` |
| Whirlwind: Total Chaos | `whirltc_070` | `S11.vbs` |

See [Other machines](User-Guide.md#other-machines).

## Spooky, American, Dutch, Barrels of Fun, Pinball Brothers, Haggis Pinball, Heighway Pinball and HEXA Pinball

These need VPMU 1.3.0 or later. Halloween, Ultraman, The Big Lebowski and Bride
of Pinbot 2.0 need 1.4.1; Jurassic Park 1.15.0 MOD, the Uncanny X-Men set name,
Beetlejuice, Texas Chainsaw Massacre, Galactic Tank Force and Looney Tunes need
1.4.2 to 1.4.3; Labyrinth, Dune, Winchester Mystery House, Alien and Fathom
Revisited need 1.4.5; Predator 1.0.2, Alien 4.14, Heighway Pinball's Alien and
Batman 66 SLE need 1.4.6 or later; Oktoberfest, Legends of Valhalla, Barry O's
BBQ Challenge, The 3 Musketeers and Space Hunt need 1.4.7. Make their ROM sets
with **Add a game** in VPMU, then import the ZIP. Their tables load no system
script. The Big Lebowski's set is about 7 GB, so importing it takes a while. In
VPMU 1.4.7, Fathom Revisited, The 3 Musketeers and Space Hunt sets are made on
Windows only, and some games ask to download parts VPMU does not ship, such as
Godot, Python, MPF or Debian packages.

| Game | Maker | ROM set |
| --- | --- | --- |
| Alice Cooper's Nightmare Castle | Spooky Pinball | `acnc_1105` |
| Beetlejuice | Spooky Pinball | `beetlejuice_261119` |
| The Big Lebowski | Dutch Pinball | `tbl_115` |
| Bride of Pinbot 2.0 | Dutch Pinball | `bop2_121` |
| Evil Dead | Spooky Pinball | `evildead_261030` |
| Galactic Tank Force | American Pinball | `tank_260727b` |
| Halloween | Spooky Pinball | `halloween_119` |
| Hot Wheels | American Pinball | `hotwheels_211024` |
| Houdini | American Pinball | `houdini_211025` |
| Looney Tunes | Spooky Pinball | `looney_261016` |
| Rick and Morty | Spooky Pinball | `rickmorty_230322` |
| Scooby-Doo, Where Are You! | Spooky Pinball | `scooby_260930` |
| Texas Chainsaw Massacre | Spooky Pinball | `tcm_121` |
| Ultraman: Kaiju Rumble! | Spooky Pinball | `ultraman_119` |
| Labyrinth | Barrels of Fun | `labyrinth_260130` |
| Dune | Barrels of Fun | `dune_261117` |
| Winchester Mystery House | Barrels of Fun | `winchester_261112` |
| Alien | Pinball Brothers | `alien_40`, `alien_414` |
| Alien (Heighway Pinball) | Heighway Pinball | `alienh_14`, `alienh_18` |
| Barry O's BBQ Challenge | American Pinball | `bbq_240704` |
| Fathom Revisited | Haggis Pinball | `fathomr_240529` |
| Legends of Valhalla | American Pinball | `lov_250827` |
| Oktoberfest | American Pinball | `okto_220919` |
| Predator | Pinball Brothers | `predator_102` |
| Space Hunt | HEXA Pinball | `spacehunt_0998` |
| The 3 Musketeers | HEXA Pinball | `t3m_1002` |

## SPIKE 1

SPIKE 1 machines appear in **Supported Tables** marked **(ROM building only)**. The app
can build their ROM sets but cannot play them.

[Back to the user guide](User-Guide.md#prepare-and-play)
