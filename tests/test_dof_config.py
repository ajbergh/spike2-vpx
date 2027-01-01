import pytest

from spike2_vpx import dof_config


def test_uses_configured_cabinet(tmp_path):
    config = tmp_path / "Config"
    config.mkdir()
    cabinet = config / "My cabinet.xml"
    cabinet.write_text('<Cabinet xmlns="urn:dof" />', encoding="utf-8")
    (config / "Cabinet.xml").touch()
    (config / "GlobalConfig_B2SServer.xml").write_text(
        r"<GlobalConfig><CabinetConfigFilePatterns><FilePattern>{GlobalConfigDir}\My cabinet.xml</FilePattern>"
        r"</CabinetConfigFilePatterns></GlobalConfig>", encoding="utf-8")

    assert dof_config.find_cabinet([tmp_path / "x64"]) == cabinet


def test_finds_a_conventional_cabinet_without_a_global_config(tmp_path):
    cabinet = tmp_path / "Cabinet.xml"
    cabinet.touch()
    assert dof_config.find_cabinet([tmp_path]) == cabinet


def test_finds_controller_inis_preferring_directoutputconfig(tmp_path):
    for name in ("ledcontrol30.ini", "directoutputconfig30.ini", "directoutputconfig.ini", "notes.ini"):
        (tmp_path / name).touch()
    assert dof_config.find_ini_files([tmp_path, tmp_path / "missing"]) == {
        1: tmp_path / "directoutputconfig.ini",
        30: tmp_path / "directoutputconfig30.ini",
    }


@pytest.mark.parametrize("payload, expected", [
    (b"\xef\xbb\xbf[Config DOF]\r\nafm,S1\r\n", True),
    (b"; caf\xe9\n[config outs]\n", True),
    (b"[Colors DOF]\nRed=#FF0000\n", False),
])
def test_config_section_detection(tmp_path, payload, expected):
    path = tmp_path / "directoutputconfig30.ini"
    path.write_bytes(payload)
    assert dof_config.has_config_section(path) is expected

def test_reads_cabinet_toys_images_and_lighting_positions(tmp_path):
    cabinet = tmp_path / "Cabinet.xml"
    cabinet.write_text("""<Cabinet xmlns="urn:dof">
      <OutputControllers>
        <TeensyStripController><Name>Strip driver</Name></TeensyStripController>
        <Pinscape><Name>Main Pinscape</Name></Pinscape>
      </OutputControllers>
      <Toys>
        <LedStrip><Name>LeftStrip</Name><OutputControllerName>Strip driver</OutputControllerName>
          <Width>1</Width><Height>96</Height></LedStrip>
        <LedStrip><Name>PF Right</Name><OutputControllerName>Strip driver</OutputControllerName>
          <Width>1</Width><Height>48</Height></LedStrip>
        <RGBAToy><Name>Undercab</Name><OutputControllerName>Main Pinscape</OutputControllerName></RGBAToy>
        <RGBAToy><Name>Speaker Rings</Name><OutputControllerName>Main Pinscape</OutputControllerName></RGBAToy>
        <LedStrip><Name>Expression Topper</Name><OutputControllerName>Strip driver</OutputControllerName>
          <Width>1</Width><Height>20</Height></LedStrip>
        <LedStrip><Name>PF Back</Name><OutputControllerName>Strip driver</OutputControllerName>
          <Width>1</Width><Height>30</Height></LedStrip>
        <RGBAToy><Name>Start Button</Name><OutputControllerName>Main Pinscape</OutputControllerName></RGBAToy>
        <DigitalOutput><Name>Knocker</Name></DigitalOutput>
        <LedWizEquivalent><Name>LWE 30</Name><LedWizNumber>30</LedWizNumber><Outputs /></LedWizEquivalent>
      </Toys>
    </Cabinet>""", encoding="utf-8")

    info = dof_config.parse_cabinet_info(dof_config.xml_root(cabinet), cabinet)

    assert info.path == cabinet
    assert info.controllers == {"Strip driver", "Main Pinscape"}
    assert [(toy.name, toy.kind, toy.position, toy.pixels) for toy in info.toys] == [
        ("LeftStrip", "LedStrip", "left", 96),
        ("PF Right", "LedStrip", "right", 48),
        ("Undercab", "RGBAToy", "undercab", None),
        ("Speaker Rings", "RGBAToy", "speaker", None),
        ("Expression Topper", "LedStrip", "topper", 20),
        ("PF Back", "LedStrip", "back", 30),
        ("Start Button", "RGBAToy", "", None),
        ("Knocker", "DigitalOutput", "", None),
    ]
