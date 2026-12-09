"""Route verified Stern game events to the current Native DOF session."""
import ctypes
import json
import os
if os.name == "nt":
    from ctypes import wintypes
else:
    wintypes = None
from pathlib import Path, PureWindowsPath
import re
import struct
import threading
import time

PROFILES = {'07248b9da0537552521c6f3045a21c5e0d6e829061ba7351ce0069f43ea7ee82': {'audit_descriptors': 190847556,
                                                                      'audit_records': 190860272,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 191116360,
                                                                                                 191126332],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                191117048,
                                                                                                191127020]},
                                                                      'build_note': '040000001400000003000000474e550066598f6b2492c79f8d439e9623a7b501fa979156',
                                                                      'dof_profiles': ('rush_le',
                                                                                       'rush2112_b2s'),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'rush_le'},
 '0b915bff0d924ebf6f8022bde6a64a66aa2784d446b2c1eb1655ab3dc9633434': {'audit_descriptors': 6191968,
                                                                      'audit_records': 6209936,
                                                                      'audits': {'AUD_CYBORG_MULTIBALL_STARTED': [8904,
                                                                                                                  284,
                                                                                                                  271,
                                                                                                                  6405400,
                                                                                                                  6415532],
                                                                                 'AUD_MUMMY_MULTIBALL_STARTED': [8903,
                                                                                                                 262,
                                                                                                                 249,
                                                                                                                 6405752,
                                                                                                                 6415884],
                                                                                 'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 6407880,
                                                                                                 6418012],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                6408568,
                                                                                                6418700]},
                                                                      'build_note': '040000001400000003000000474e5500ac4567c30328828849093d1ec87124bd4d6fcffa',
                                                                      'dof_profiles': ('im_lotb',
                                                                                       'ironmaiden_lotb'),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'qualification': (8909,
                                                                                        6155860,
                                                                                        6439684,
                                                                                        5524256,
                                                                                        24),
                                                                      'title': 'iron_maiden_le'},
 '164b7f3f45e9e2a7a5e36e7a7f84c2e53da1c9d366f92c21eb5b1f8ceedb7550': {'audit_descriptors': 116865684,
                                                                      'audit_records': 116885628,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 117179216,
                                                                                                 117188916],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                117179904,
                                                                                                117189604]},
                                                                      'build_note': '040000001400000003000000474e5500682df1d6bc89f81b86ddd2bee725a7445c5f15d4',
                                                                      'dof_profiles': ('mtl_180h',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'metallica_spike'},
 '164c33eafe9184c73f331579738e93746c688401d1fb253b35cbb2064f8e34be': {'audit_descriptors': 5977744,
                                                                      'audit_records': 5992076,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 6210688,
                                                                                                 6217432],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                6211376,
                                                                                                6218120]},
                                                                      'build_note': '040000001400000003000000474e55005392f23be26f3a81d9ea8728633e0661c929993d',
                                                                      'dof_profiles': ('gotg_2020',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'guardians_le'},
 '1ef5f146275ede3cfff2d0d884a2f1a98ef0099703a8a3b418b22367a4423f91': {'audit_descriptors': 6295236,
                                                                      'audit_records': 6307172,
                                                                      'audits': {'AUD_FINAL_BATTLE_STARTED': [8907,
                                                                                                              220,
                                                                                                              210,
                                                                                                              6512160,
                                                                                                              6522632],
                                                                                 'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 6513664,
                                                                                                 6524136],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                6514352,
                                                                                                6524824]},
                                                                      'build_note': '040000001400000003000000474e55005c2f7cb4859d3d752adf9dad76dca1d633259250',
                                                                      'dof_profiles': ('tmnt',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'turtles_pro'},
 '2606095e36dc8459c1d2464b5b0194e35684e6c47c18b2240cf9f338e2d8bf27': {'audit_descriptors': 62509712,
                                                                      'audit_records': 62521284,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 62922168,
                                                                                                 62934600],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                62922856,
                                                                                                62935288]},
                                                                      'build_note': '040000001400000003000000474e5500fd94c0e110a5e14e47f1331ae280cf8a6fd0ee56',
                                                                      'dof_profiles': ('jpsfoofighters',
                                                                                       'foofighterspup'),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'foo_fighters_le'},
 '2696f6800b4f192bf3edb5d5978a0bcd5bce474ea02f2952deeace5d90926a64': {'audit_descriptors': 7519048,
                                                                      'audit_records': 7529216,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 7871088,
                                                                                                 7879712],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                7871776,
                                                                                                7880400]},
                                                                      'build_note': '040000001400000003000000474e55006f10eda9309209e916dc50b19068c8c007edee70',
                                                                      'dof_profiles': ('dungeons_and_dragons_le',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'dungeons_and_dragons_le'},
 '3e1281563cd4fe5024668b78998276e61388e4a64a530a782e82c9bd84c9d2ae': {'audit_descriptors': 5573716,
                                                                      'audit_records': 5587216,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 5757712,
                                                                                                 5765676],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                5758400,
                                                                                                5766364]},
                                                                      'build_note': '040000001400000003000000474e5500aac81f1433b93fa454f6fe6b8fb2a8207512da58',
                                                                      'dof_profiles': ('beatles2013',
                                                                                       'seawitch',
                                                                                       'seawitfp'),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'beatles'},
 '44a30be1ead0b0c0e84593491a0416bd1595fabed5f4f6fd262503fc0addd8dd': {'audit_descriptors': 7226296,
                                                                      'audit_records': 7243484,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 7512880,
                                                                                                 7527916],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                7513568,
                                                                                                7528604]},
                                                                      'build_note': '040000001400000003000000474e5500696d19dc2a56d986548557a8697e64a42286c374',
                                                                      'dof_profiles': ('jurassic', 'jp30le'),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'jurassic_park_le'},
 '5704cf8863893fe22f8f2d956aee9d0bcf8f6e9bd6f21206217bd1a1add65e1b': {'audit_descriptors': 6306004,
                                                                      'audit_records': 6317940,
                                                                      'audits': {'AUD_FINAL_BATTLE_STARTED': [8907,
                                                                                                              220,
                                                                                                              210,
                                                                                                              6524248,
                                                                                                              6534824],
                                                                                 'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 6525752,
                                                                                                 6536328],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                6526440,
                                                                                                6537016]},
                                                                      'build_note': '040000001400000003000000474e550086ece4292d7c856d675a343c29997a8cf6fc6177',
                                                                      'dof_profiles': ('tmnt',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'turtles_le'},
 '62b5328fe3277af12b90c62e80cc2d63f801e6df54b2fd78fa7d16ea1399af0a': {'audit_descriptors': 8208156,
                                                                      'audit_records': 8223888,
                                                                      'audits': {'AUD_MODE_ENCOUNTER_BEACH_PANIC_STARTED': [8905,
                                                                                                                            258,
                                                                                                                            248,
                                                                                                                            8747792,
                                                                                                                            8762868],
                                                                                 'AUD_MODE_ENCOUNTER_NIGHT_SWIM_STARTED': [8905,
                                                                                                                           256,
                                                                                                                           246,
                                                                                                                           8747824,
                                                                                                                           8762900],
                                                                                 'AUD_MODE_ENCOUNTER_POND_ATTACK_STARTED': [8905,
                                                                                                                            262,
                                                                                                                            252,
                                                                                                                            8747728,
                                                                                                                            8762804],
                                                                                 'AUD_MODE_ENCOUNTER_RAFT_ATTACK_STARTED': [8905,
                                                                                                                            264,
                                                                                                                            254,
                                                                                                                            8747696,
                                                                                                                            8762772],
                                                                                 'AUD_MODE_ENCOUNTER_SCARS_STARTED': [8905,
                                                                                                                      260,
                                                                                                                      250,
                                                                                                                      8747760,
                                                                                                                      8762836],
                                                                                 'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 8749904,
                                                                                                 8764980],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                8750592,
                                                                                                8765668]},
                                                                      'build_note': '040000001400000003000000474e55004c67d719f9bb9a4b54f6467f0b90a2eea7db1337',
                                                                      'dof_profiles': ('jaws',
                                                                                       'jaws_50th_anniversary',
                                                                                       'jaws_50th_anniversarynopup'),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'qualification': (8908,
                                                                                        8134808,
                                                                                        8798680,
                                                                                        7356120,
                                                                                        176),
                                                                      'title': 'jaws_le'},
 '84a08487f327c5a44ec82a52786137dc1f1e0c3004b057127b08b35dddfbf30c': {'audit_descriptors': 6128988,
                                                                      'audit_records': 6143216,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 6342640,
                                                                                                 6349424],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                6343328,
                                                                                                6350112]},
                                                                      'build_note': '040000001400000003000000474e55005d65ae9c2a7110f1ecd364a60291f1f20fe25a94',
                                                                      'dof_profiles': ('aerosmith',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'aerosmith'},
 '8b333e745ed329d426ca0809ac1c0785a736d2fb5b93a775e911208fdf453558': {'audit_descriptors': 7958812,
                                                                      'audit_records': 7982968,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 8248736,
                                                                                                 8261260],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                8249424,
                                                                                                8261948]},
                                                                      'build_note': '040000001400000003000000474e5500873c81cd278facb5f9cd5318b39d1a8a7de6dbd5',
                                                                      'dof_profiles': ('b66_orig',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'batman'},
 '9ef129ff1586ca962ee5fb33966deeacf32644d431a5b62d38a4c8d487160b19': {'audit_descriptors': 6610824,
                                                                      'audit_records': 6627732,
                                                                      'audits': {'AUD_JUGGERNAUT_BATTLE_STARTS': [8906,
                                                                                                                  210,
                                                                                                                  206,
                                                                                                                  6930680,
                                                                                                                  6940708],
                                                                                 'AUD_MYSTIQUE_BATTLE_STARTS': [8906,
                                                                                                                214,
                                                                                                                210,
                                                                                                                6930616,
                                                                                                                6940644],
                                                                                 'AUD_SABRETOOTH_BATTLE_STARTS': [8906,
                                                                                                                  218,
                                                                                                                  214,
                                                                                                                  6930552,
                                                                                                                  6940580],
                                                                                 'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 6932120,
                                                                                                 6942148],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                6932808,
                                                                                                6942836]},
                                                                      'build_note': '040000001400000003000000474e5500df6fb268fd7a0d1ca747aa647d2492112e26eaa0',
                                                                      'dof_profiles': ('jpsdeadpool',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'deadpool_pro'},
 'a0c4df719036ea6173eb5f36a0454c90d022b349dfb77146892e940fa1f970b3': {'audit_descriptors': 62455336,
                                                                      'audit_records': 62466908,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 62834304,
                                                                                                 62846640],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                62834992,
                                                                                                62847328]},
                                                                      'build_note': '040000001400000003000000474e55005b1ae512998e10022e4ad70e7cc225e4f7c6851b',
                                                                      'dof_profiles': ('jpsfoofighters',
                                                                                       'foofighterspup'),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'foo_fighters_pro'},
 'a4bf341bd4b1424b9b2081fb94a795f8452cc5af44ca0e490f075012316d31cb': {'audit_descriptors': 8103128,
                                                                      'audit_records': 8123804,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 8463752,
                                                                                                 8474136],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                8464440,
                                                                                                8474824]},
                                                                      'build_note': '040000001400000003000000474e5500ff9e9759b613b4b6616e240cad065e02a0a29705',
                                                                      'dof_profiles': ('bond',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'james_bond_le'},
 'a66303b42e27a938522ffd8044b385b4755b3f5f541fb76117772d0dce7f79dd': {'audit_descriptors': 6228872,
                                                                      'audit_records': 6238884,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 6438664,
                                                                                                 6446876],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                6439352,
                                                                                                6447564]},
                                                                      'build_note': '040000001400000003000000474e5500af17f49ef701a034c33b191137fc48ac7e95c50c',
                                                                      'dof_profiles': ('bksor', 'bksorle'),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'sword_of_rage_le'},
 'a8586d5a1007a472ca8a204230085200744e03a27ebf16f8e3bcc67f81555fe8': {'audit_descriptors': 6529720,
                                                                      'audit_records': 6541396,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 6872344,
                                                                                                 6879628],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                6873032,
                                                                                                6880316]},
                                                                      'build_note': '040000001400000003000000474e550026447ca178660bd0242db49b7dd77324799ef2f2',
                                                                      'dof_profiles': ('johnwick',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'john_wick_le'},
 'af6b2f8a4b3d18498f024d75284fdf1c3e02faf3bbdd021eca71f104285a11fa': {'audit_descriptors': 7484396,
                                                                      'audit_records': 7499400,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 8018424,
                                                                                                 8030556],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                8019112,
                                                                                                8031244]},
                                                                      'build_note': '040000001400000003000000474e550044b2593c5b6036a506bc3598e4a7aae7e638618a',
                                                                      'dof_profiles': ('godzilla',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'godzilla_le'},
 'b4994e63951f6ef3c2353b02395533e866a847b5008bbdf47f1f81c09872dd44': {'audit_descriptors': 7165060,
                                                                      'audit_records': 7182248,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 7448656,
                                                                                                 7463660],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                7449344,
                                                                                                7464348]},
                                                                      'build_note': '040000001400000003000000474e55009cdf552999da391e58f66f4013700b7a32dc2644',
                                                                      'dof_profiles': ('jurassic',
                                                                                       'jurassic_pro'),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'jurassic_park_pro'},
 'bb060e1bb26f3e518492489c605e3ab50235bbd193cf7479c5e77dc6b61f606e': {'audit_descriptors': 5981984,
                                                                      'audit_records': 5996316,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 6202608,
                                                                                                 6209400],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                6203296,
                                                                                                6210088]},
                                                                      'build_note': '040000001400000003000000474e550024a04e247623796fea1f44a4394fae8184a7f006',
                                                                      'dof_profiles': ('gotg_2020',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'guardians'},
 'c45a68bea7c8ca6e04dcd419f0ed30de9a0f2a72bfea741f2bb43bc0726e4d04': {'audit_descriptors': 6450592,
                                                                      'audit_records': 6462268,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 6790832,
                                                                                                 6798084],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                6791520,
                                                                                                6798772]},
                                                                      'build_note': '040000001400000003000000474e55002972fb0ac6010c91698a9ba01e73963a4b2eb896',
                                                                      'dof_profiles': ('johnwick',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'john_wick_pro'},
 'd8c93bc41988286c08c13fcd787762502db0d65f2be6a98fac468e49ba548039': {'audit_descriptors': 6937040,
                                                                      'audit_records': 6949912,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 7174272,
                                                                                                 7184264],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                7174960,
                                                                                                7184952]},
                                                                      'build_note': '040000001400000003000000474e5500cd25e92f47802294de518137f61805fb8baefbbe',
                                                                      'dof_profiles': ('mandalorian',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'mando_le'},
 'ee03eba63d0da90439cc878fbfeb7199c92a309a84e990c3680e78020d2a9219': {'audit_descriptors': 5656164,
                                                                      'audit_records': 5669664,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 5864672,
                                                                                                 5872024],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                5865360,
                                                                                                5872712]},
                                                                      'build_note': '040000001400000003000000474e5500b8caff2cf23fc8cce1d5a8ca8aa232b29f204758',
                                                                      'dof_profiles': ('mmunsters',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'munsters_pro'},
 'f65abd66d36979deb780cbb7e687cd40dfb0676391ccedb8bc87ad921b84c3cc': {'audit_descriptors': 8114484,
                                                                      'audit_records': 8135160,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 8470080,
                                                                                                 8480392],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                8470768,
                                                                                                8481080]},
                                                                      'build_note': '040000001400000003000000474e55006bfb4945afae58046608aea811d2b2139c2d732d',
                                                                      'dof_profiles': ('bond',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'james_bond_pro'},
 'fee7abfa8569fef905dbfba8146867b7a4efda672fca2614eb2f1ad708fbd7a6': {'audit_descriptors': 6404284,
                                                                      'audit_records': 6418248,
                                                                      'audits': {'balls_saved': [8902,
                                                                                                 128,
                                                                                                 116,
                                                                                                 6720560,
                                                                                                 6728112],
                                                                                 'extra_ball': [8901,
                                                                                                79,
                                                                                                73,
                                                                                                6721248,
                                                                                                6728800]},
                                                                      'build_note': '040000001400000003000000474e55000a09ad9031b2a828ce8fb7e013965b7c859b171b',
                                                                      'dof_profiles': ('starwarsbh',),
                                                                      'elf_address': 32768,
                                                                      'note_address': 33128,
                                                                      'title': 'star_wars_pro'}}
PERSISTENT_SIZE = 14


class Region(ctypes.Structure):
    _fields_ = [
        ("base", ctypes.c_uint64), ("allocation", ctypes.c_uint64),
        ("allocation_protect", ctypes.c_uint32), ("partition", ctypes.c_uint16),
        ("padding", ctypes.c_uint16), ("size", ctypes.c_uint64),
        ("state", ctypes.c_uint32), ("protect", ctypes.c_uint32),
        ("type", ctypes.c_uint32), ("tail_padding", ctypes.c_uint32),
    ]


class ProcessReader:
    def __init__(self, pid):
        if os.name != "nt" or ctypes.sizeof(ctypes.c_void_p) != 8:
            raise RuntimeError("This tool needs the 64-bit Windows SPIKE2 installation.")
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        pvoid = ctypes.c_void_p
        size = ctypes.c_size_t

        def bind(name, args, restype):
            function = getattr(api, name)
            function.argtypes = args
            function.restype = restype
            return function

        open_process = bind("OpenProcess", (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD), pvoid)
        self.close_handle = bind("CloseHandle", (pvoid,), wintypes.BOOL)
        image_name = bind("QueryFullProcessImageNameW", (pvoid, wintypes.DWORD, wintypes.LPWSTR,
                                                        ctypes.POINTER(wintypes.DWORD)), wintypes.BOOL)
        self.query = bind("VirtualQueryEx", (pvoid, pvoid, ctypes.POINTER(Region), size), size)
        self.read_memory = bind("ReadProcessMemory", (pvoid, pvoid, pvoid, size, ctypes.POINTER(size)),
                                wintypes.BOOL)
        self.handle = open_process(0x0410, False, pid)  # query and read only
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            filename = ctypes.create_unicode_buffer(32768)
            length = wintypes.DWORD(len(filename))
            if not image_name(self.handle, 0, filename, ctypes.byref(length)):
                raise ctypes.WinError(ctypes.get_last_error())
            if PureWindowsPath(filename.value).name.lower() != "s2v-engine.exe":
                raise ValueError("The recorded session does not belong to s2v-engine.exe.")
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        self.close()

    def close(self):
        if self.handle:
            self.close_handle(self.handle)
            self.handle = None

    def read(self, address, size):
        data = ctypes.create_string_buffer(size)
        received = ctypes.c_size_t()
        if not self.read_memory(self.handle, address, data, size, ctypes.byref(received)) or received.value != size:
            return None
        return data.raw

    def candidates(self, elf_address):
        address = 0
        tried = set()
        while address < (1 << 48):
            region = Region()
            if self.query(self.handle, address, ctypes.byref(region), ctypes.sizeof(region)) != ctypes.sizeof(region):
                return
            # UnSpike reserves the guest on a 16 MiB grid. The ELF header
            # begins at guest 0x8000, including when its first region is a view.
            if region.state == 0x1000 and region.protect & 0xee and not region.protect & 0x100:
                for base in (region.allocation, region.base - elf_address):
                    if base > 0 and base not in tried:
                        tried.add(base)
                        yield base
            next_address = region.base + region.size
            if next_address <= address:
                return
            address = next_address


def find_guest_base(reader, profile):
    elf_address = profile["elf_address"]
    build_note = bytes.fromhex(profile["build_note"])
    for base in reader.candidates(elf_address):
        if reader.read(base + elf_address, 4) != b"\x7fELF":
            continue
        if reader.read(base + profile["note_address"], len(build_note)) != build_note:
            continue
        for _, audit, slot, persistent, players in profile["audits"].values():
            descriptor = reader.read(base + profile["audit_descriptors"] + 28*audit + 14, 2)
            table = reader.read(base + profile["audit_records"] + 16*slot, 8)
            if descriptor != struct.pack("<H", slot) or table != struct.pack("<II", persistent, players):
                break
        else:
            return base
    raise ValueError("The known ROM build in memory could not be verified.")


def read_audits(reader, base, audit_mapping):
    snapshot = {}
    for name, (_, _, _, address, _) in audit_mapping.items():
        data = reader.read(base + address, PERSISTENT_SIZE)
        if data is None:
            continue
        checksum, = struct.unpack_from("<H", data, 12)
        if checksum == (~sum(data[:12]) & 0xffff):
            lifetime, _, period = struct.unpack_from("<III", data)
            snapshot[name] = lifetime, period
    return snapshot


class AwardChanges:
    def __init__(self, audits):
        self.event_by_audit = {name: spec[0] for name, spec in audits.items()}
        self.previous = {}

    def sample(self, snapshot, now):
        fired = set()
        for name, (lifetime, period) in snapshot.items():
            previous = self.previous.get(name)
            if previous is None:
                self.previous[name] = (lifetime, period, now)
                continue
            before, period_before, since = previous
            if (lifetime, period) == (before, period_before):
                continue
            if now - since >= 0.75:
                delta = lifetime - before
                if delta > 0 and delta == period - period_before:
                    fired.add(self.event_by_audit[name])
                self.previous[name] = (lifetime, period, since)
            else:
                self.previous[name] = (lifetime, period, now)
        return sorted(fired)


def read_qualification(reader, base, spec):
    event, current_player, rule, vtable, size = spec
    player_data = reader.read(base + current_player, 1)
    if not player_data or player_data[0] not in (1, 2, 3, 4):
        return None
    player = player_data[0]
    state = reader.read(base + rule, size)
    if not state or reader.read(base + current_player, 1) != player_data:
        return None
    if struct.unpack_from("<I", state)[0] != vtable:
        return None
    if event == 8908:
        # The two possible Ready Barrel shots share this predicate. Which
        # shot is ready depends on a separate ROM condition, not whether
        # Ready Barrel has been qualified.
        lock_variant, = struct.unpack_from("<I", state, 0x9c + 4*player)
        multiball_ready = state[0x97 + player] == (3 if lock_variant else 1)
        qualified = state[0x6f + player] > 6 and state[0x87 + player] != 0 and not multiball_ready
    else:
        # Trooper lock availability set by the rule and read by its lamp renderer.
        lock_status, = struct.unpack_from("<I", state, 4 + 4*player)
        qualified = lock_status == 1
    return player, qualified


class QualificationChanges:
    def __init__(self):
        self.previous = None
        self.confirmed = None

    def sample(self, snapshot):
        previous = self.previous
        self.previous = snapshot
        if snapshot is None or (previous and previous[0] != snapshot[0]):
            self.confirmed = None
        if snapshot is None or snapshot != previous:
            return False
        # Seed a baseline on attach or on a player change. A second matching
        # read keeps a partially updated game tick from firing an event.
        triggered = self.confirmed == (snapshot[0], False) and snapshot[1]
        self.confirmed = snapshot
        return triggered


def attach(bridge, host, log):
    if getattr(bridge, "_stern_award_host", None) is host:
        return
    if not host.how.startswith("VPX 10.9 libdof"):
        return
    bridge._stern_award_host = host
    if getattr(host, "caption_events", None) == {}:
        return
    rig = getattr(bridge, "rig", None)
    if getattr(rig, "label", None) != "native engine":
        return
    threading.Thread(target=_watch, args=(bridge, host, rig, log),
                     name="SternAwards", daemon=True).start()


def _watch(bridge, host, rig, log):
    def current():
        return bridge.dof is host and host.up and bridge.rig is rig

    try:
        metadata = json.loads((rig.session / "session.json").read_text(encoding="utf-8"))
        if Path(metadata["session"]).resolve() != rig.session.resolve() or metadata["title"] != rig.title:
            return
        with rig.logfile.open("rb") as log_file:
            header = log_file.read(4096)
        digest = re.search(rb"^ELF SHA-256 ([0-9a-fA-F]{64})\s*$", header, re.M)
        profile = PROFILES.get(digest[1].decode().lower()) if digest else None
        rom = host.rom.casefold()
        routes = getattr(host, "caption_events", None)
        if (not profile or profile["title"] != rig.title.casefold()
                or (routes is None and
                    not any(rom == alias or rom.startswith(alias + "_") for alias in profile["dof_profiles"]))):
            log("Stern award captions inactive for %s: no verified ROM and DOF profile match." % host.rom)
            return
        with ProcessReader(int(metadata["pid"])) as process:
            base = find_guest_base(process, profile)
            log("Stern award captions: audit counters attached to Native DOF for %s." % host.rom)
            detector = AwardChanges(profile["audits"])
            qualification = profile.get("qualification")
            qualification_changes = QualificationChanges()
            while current():
                snapshot = read_audits(process, base, profile["audits"])
                events = detector.sample(snapshot, time.monotonic())
                if qualification and qualification_changes.sample(read_qualification(process, base, qualification)):
                    events.append(qualification[0])
                for logical in events:
                    event = logical if routes is None else routes.get(logical)
                    if event is not None and current():
                        host.send("E", event, 1)
                        host.send("E", event, 0)
                time.sleep(0.025)
    except Exception as error:
        log("Stern award captions inactive: " + str(error))
