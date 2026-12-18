from hibyloader.appconfig import Config

def test_round_trip(tmp_path):
    c = Config(data_dir=tmp_path)
    c.card_root = "E:\\"
    c.save()
    c2 = Config(data_dir=tmp_path)
    assert c2.card_root == "E:\\"

def test_missing_file_defaults(tmp_path):
    assert Config(data_dir=tmp_path).card_root is None

def test_corrupt_file_defaults(tmp_path):
    (tmp_path / "config.json").write_text("{nope", encoding="utf-8")
    assert Config(data_dir=tmp_path).card_root is None
