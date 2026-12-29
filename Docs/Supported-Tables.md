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

## Stern SPIKE 2 ROM sets

These come from the offline catalog (`catalogs/vpmu.json`), derived from the
pinned VPMU ROM builder. At startup the app also queries the installed VPMU
plugin's library API and adds any ROM sets a newer VPMU supports, so a VPMU
update can add new sets without waiting for a new SPIKE 2 VPX build. Bundled
entries and `catalogs/vpmu.json` stay as the offline fallback.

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

## Spooky, American, Dutch, Barrels of Fun, Pinball Brothers, Heighway Pinball and Haggis Pinball

These need VPMU 1.3.0 or later. Halloween, Ultraman, The Big Lebowski and Bride
of Pinbot 2.0 need 1.4.1; Jurassic Park 1.15.0 MOD, the Uncanny X-Men set name,
Beetlejuice, Texas Chainsaw Massacre, Galactic Tank Force and Looney Tunes need
1.4.2 to 1.4.3; Labyrinth, Dune, Winchester Mystery House, Alien and Fathom
Revisited need 1.4.5; Batman 66 SLE, Alien 4.14, Heighway Pinball's Alien 1.4
and 1.8, and Predator need 1.4.6. Make their ROM sets with **Add a game** in VPMU, then
import the ZIP. Their tables load no system script. The Big Lebowski's set is
about 7 GB, so importing it takes a while. In VPMU 1.4.6, Barrels of Fun's Dune
and Winchester Mystery House, Pinball Brothers, Heighway Pinball and Haggis
Pinball sets are made on Windows only, and Godot games and Fathom Revisited ask
to download parts VPMU does not ship.

| Game | Maker | ROM set |
| --- | --- | --- |
| Alice Cooper's Nightmare Castle | Spooky Pinball | `acnc_1105` |
| Beetlejuice | Spooky Pinball | `beetlejuice_261119` |
| Alien | Pinball Brothers | `alien_40`, `alien_414` |
| Predator | Pinball Brothers | `predator_102` |
| Alien (Heighway 1.4) | Heighway Pinball | `alienh_14` |
| Alien (Heighway 1.8) | Heighway Pinball | `alienh_18` |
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
| Fathom Revisited | Haggis Pinball | `fathomr_240529` |

## Stern SPIKE 3 (experimental)

These 21 sets are experimental and need a VPMU plugin built with Spike 3 support from
the [ajbergh/vpmu spike3-support branch](https://github.com/ajbergh/vpmu/tree/spike3-support).
Official VPMU 1.4.6 releases do not include them. A set is a self-contained stored ZIP of
the extracted card filesystem (`games/<title>/...`, `lib/...`, `usr/...`), which VPMU's
**Add a game** makes from a card folder or secure card, or `scripts/spike3/import_root.py`
makes from an extracted folder. Import the ZIP in **Games**. Tables must create
`VPMU.Controller` and use the set as `GameName`; they load no system script. The app checks
the ZIP layout, stored/unencrypted format, and the game executable's SHA-256 before
importing. Releases without a published executable digest must keep their `<set>.zip`
filename so the app can identify them. The fork's expression lighting support reports
the cabinet and speaker WS2812 strips as lamps, so the app's DOF overlay drives the
cabinet strips and speaker rings. This special branch disables the app's VPMU
repair, restore and auto-update controls so it cannot replace the locally built Spike 3
plugin; copy that plugin into the player's `plugins\vpmu` folder manually.

| Game | ROM sets |
| --- | --- |
| AC/DC Remastered | `acdr_087h` |
| Fallout | LE `fallout_080h`; Pro `fallout_080`, `fallout_081` |
| Pokemon | LE `pokemon_081h`, `pokemon_082h`, `pokemon_083h`, `pokemon_084h`, `pokemon_085h`, `pokemon_086h`, `pokemon_087h`, `pokemon_088h`; Pro `pokemon_085` |
| Star Wars | LE `swars_085h`, `swars_097h`, `swars_098h` |
| Transformers MTMTE | LE `tfmt_086h`, `tfmt_087h`, `tfmt_100h` |
| The Walking Dead Remastered | LE `twdr_091h`, `twdr_093h` |

## SPIKE 1

SPIKE 1 machines appear in **Supported Tables** marked **(ROM building only)**. The app
can build their ROM sets but cannot play them.

[Back to the user guide](User-Guide.md#prepare-and-play)
