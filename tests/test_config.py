from jobagent import config


def test_env_var_wins(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("FOO=fromfile\n")
    monkeypatch.setattr(config, "ENV_PATH", tmp_path / ".env")
    config._reset_cache()
    monkeypatch.setenv("FOO", "fromenv")
    assert config.get("FOO") == "fromenv"


def test_dotenv_fallback_and_quotes(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("# comment\nBAR='quoted value'\nBAZ=plain\n")
    monkeypatch.setattr(config, "ENV_PATH", tmp_path / ".env")
    config._reset_cache()
    monkeypatch.delenv("BAR", raising=False)
    assert config.get("BAR") == "quoted value"
    assert config.get("BAZ") == "plain"
    assert config.get("MISSING") is None


def test_no_env_file(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ENV_PATH", tmp_path / "nope.env")
    config._reset_cache()
    assert config.get("ANYTHING_ABSENT") is None
