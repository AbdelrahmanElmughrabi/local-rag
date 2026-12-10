from pathlib import Path

import pytest

from localrag.config import Config, ConfigError, default_data_dir, load_config


def test_missing_file_gives_defaults(tmp_path: Path):
    cfg = load_config(tmp_path / "nope.toml")
    assert cfg.host == "127.0.0.1"
    assert cfg.chat_model == "qwen3:4b-instruct"
    assert cfg.embed_model == "qwen3-embedding:0.6b"
    assert cfg.data_dir == default_data_dir()
    assert (cfg.chat_context, cfg.chat_temperature) == (8192, 0.0)
    assert (cfg.not_found_threshold, cfg.top_k, cfg.max_chunks_per_note) == (0.45, 8, 3)
    assert cfg.app_window is False
    assert cfg.auto_sync_minutes == 10
    assert cfg.embed_context == 2048


def test_file_overrides_defaults(tmp_path: Path):
    f = tmp_path / "config.toml"
    f.write_text(
        'chat_model = "qwen3:4b"\nport = 9000\ndata_dir = "D:/rag"\napp_window = true\n',
        encoding="utf-8",
    )
    cfg = load_config(f)
    assert cfg.chat_model == "qwen3:4b"
    assert cfg.port == 9000
    assert cfg.data_dir == Path("D:/rag")
    assert cfg.app_window is True


def test_unknown_key_is_rejected(tmp_path: Path):
    f = tmp_path / "config.toml"
    f.write_text('chat_modle = "typo"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="chat_modle"):
        load_config(f)


def test_invalid_toml_is_a_config_error(tmp_path: Path):
    f = tmp_path / "config.toml"
    f.write_text("this is = = not toml", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(f)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "example.com"])
def test_only_loopback_hosts_allowed(host: str):
    with pytest.raises(ValueError, match="loopback"):
        Config(host=host)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_loopback_hosts_accepted(host: str):
    assert Config(host=host).host == host


def test_default_data_dir_on_windows(monkeypatch):
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", "C:/Users/x/AppData/Local")
    assert default_data_dir() == Path("C:/Users/x/AppData/Local/LocalRAG")


def test_default_data_dir_on_linux(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", "/home/x/.local/share")
    assert default_data_dir() == Path("/home/x/.local/share/localrag")


def test_auto_sync_minutes_zero_disables_and_negative_rejected(tmp_path: Path):
    f = tmp_path / "config.toml"
    f.write_text("auto_sync_minutes = 0\n", encoding="utf-8")
    assert load_config(f).auto_sync_minutes == 0

    f.write_text("auto_sync_minutes = -5\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="auto_sync_minutes"):
        load_config(f)


def test_context_zero_means_ollamas_own_setting():
    cfg = Config(chat_context=0, embed_context=0)
    assert (cfg.chat_context, cfg.embed_context) == (0, 0)
    with pytest.raises(ValueError):
        Config(chat_context=100)
