from spike2_vpx import dof_config


def test_uses_configured_cabinet_and_lists_strips_and_other_toys(tmp_path):
    config = tmp_path / "Config"
    config.mkdir()
    cabinet = config / "My cabinet.xml"
    cabinet.write_text("""<Cabinet xmlns="urn:dof">
      <OutputControllers><TeensyStripController><Name>Strip driver</Name></TeensyStripController></OutputControllers>
      <Toys>
        <LedStrip><Name>LeftStrip</Name><OutputControllerName>Strip driver</OutputControllerName>
          <Width>1</Width><Height>96</Height></LedStrip>
        <DigitalOutput><Name>Knocker</Name></DigitalOutput>
      </Toys>
    </Cabinet>""", encoding="utf-8")
    (config / "Cabinet.xml").touch()
    (config / "GlobalConfig_B2SServer.xml").write_text(
        r"<GlobalConfig><CabinetConfigFilePatterns><FilePattern>{GlobalConfigDir}\My cabinet.xml</FilePattern>"
        r"</CabinetConfigFilePatterns></GlobalConfig>", encoding="utf-8")

    assert dof_config.find_cabinet([tmp_path / "x64"]) == cabinet
    controllers, toys = dof_config.read_cabinet(cabinet)
    assert controllers == {"Strip driver"}
    assert [(toy.name, toy.kind, toy.position, toy.pixels) for toy in toys] == [
        ("LeftStrip", "LedStrip", "left", 96), ("Knocker", "DigitalOutput", "", None)]


def test_finds_cabinet_beside_table_without_a_dof_install_path(tmp_path):
    cabinet = tmp_path / "Cabinet.xml"
    cabinet.touch()
    assert dof_config.find_cabinet([], tmp_path / "table.vpx") == cabinet
