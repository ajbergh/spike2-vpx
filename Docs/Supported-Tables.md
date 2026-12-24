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
been published or tested for it. The **Community patches** view in
[Library](User-Guide.md#community-patches) lists community reports, which are
not local test results.

## Stern SPIKE 2 ROM sets

These come from the offline catalog (`catalogs/vpmu.json`), derived from the
pinned VPMU ROM builder.

| Game | ROM sets |
| --- | --- |
| Aerosmith | Pro `aero_115`, `aero_116`; LE `aero_115h`, `aero_116h` |
| Avengers: Infinity Quest | Pro `aiq_112`; LE `aiq_110h`, `aiq_112h` |
| Batman 66 | LE `bm66_113h`, `bm66_114h` |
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
| Jurassic Park | Pro `jpark_116`; LE `jpark_116h`; Home Edition `jpark_105e` |
| King Kong: Myth of Terror Island | Pro `kkong_101`, `kkong_103`; LE `kkong_097h`, `kkong_100h`, `kkong_101h`, `kkong_103h` |
| Led Zeppelin | Pro `lz_122`; LE `lz_122h` |
| The Mandalorian | Pro `mando_145`; LE `mando_145h` |
| Metallica Remastered | LE `mtlr_104h`, `mtlr_105h` |
| The Munsters | Pro `munsters_128`; LE `munsters_128h` |
| Rush | Pro `rush_119`; LE `rush_119h` |
| Star Wars | Pro `swars_131`; LE `swars_131h`; Home Edition `swars_110e` |
| Stranger Things | Pro `stp_113`; LE `stle_112h`, `stle_113h` |
| Teenage Mutant Ninja Turtles | Pro `tmnt_159`; LE `tmnt_159h` |
| The Uncanny X-Men | Pro `uxm_098`, `uxm_098c` (Animated Series MOD); LE `uxm_098h`, `uxm_098ch` (Animated Series MOD) |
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

## Spooky, American and Dutch Pinball

These need VPMU 1.3.0 or later; Halloween, Ultraman, The Big Lebowski and Bride
of Pinbot 2.0 need VPMU 1.4.1. Make their ROM sets with **Add a game** in VPMU,
then import the ZIP. Their tables load no system script. The Big Lebowski's set
is about 7 GB, so importing it takes a while.

| Game | ROM set |
| --- | --- |
| Alice Cooper's Nightmare Castle | `acnc_1105` |
| The Big Lebowski | `tbl_115` |
| Bride of Pinbot 2.0 | `bop2_121` |
| Evil Dead | `evildead_261030` |
| Halloween | `halloween_119` |
| Hot Wheels | `hotwheels_211024` |
| Houdini | `houdini_211025` |
| Rick and Morty | `rickmorty_230322` |
| Scooby-Doo, Where Are You! | `scooby_260930` |
| Ultraman: Kaiju Rumble! | `ultraman_119` |

## SPIKE 1

SPIKE 1 machines appear in **Supported Tables** as **ROM builder only**. The app
can build their ROM sets but cannot play them.

[Back to the user guide](User-Guide.md#prepare-and-play)
