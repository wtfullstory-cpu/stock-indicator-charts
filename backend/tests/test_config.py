from app.config import is_frozen, load_settings, user_data_dir


def test_missing_values_are_none(tmp_path, monkeypatch):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    monkeypatch.delenv("SEC_CONTACT_EMAIL", raising=False)
    s = load_settings(env_file=tmp_path / ".env")  # 파일 없음
    assert s.dart_api_key is None and s.sec_contact_email is None


def test_reads_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    (tmp_path / ".env").write_text("DART_API_KEY=abc\n")
    assert load_settings(env_file=tmp_path / ".env").dart_api_key == "abc"


def test_blank_value_is_none(tmp_path, monkeypatch):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    (tmp_path / ".env").write_text("DART_API_KEY=\n")
    assert load_settings(env_file=tmp_path / ".env").dart_api_key is None


def test_reads_alphavantage_key(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
    (tmp_path / ".env").write_text("ALPHAVANTAGE_API_KEY=xyz\n")
    assert load_settings(env_file=tmp_path / ".env").alphavantage_api_key == "xyz"
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "fromenv")
    assert load_settings(env_file=tmp_path / ".env").alphavantage_api_key == "fromenv"


def test_blank_alphavantage_key_is_none(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
    assert load_settings(env_file=tmp_path / ".env").alphavantage_api_key is None
    (tmp_path / ".env").write_text("ALPHAVANTAGE_API_KEY=  \n")
    assert load_settings(env_file=tmp_path / ".env").alphavantage_api_key is None


def test_user_data_dir_honors_env_and_creates(tmp_path, monkeypatch):
    target = tmp_path / "nested" / "data"
    monkeypatch.setenv("SIC_DATA_DIR", str(target))
    assert user_data_dir() == target
    assert target.is_dir()


def test_load_settings_none_reads_only_process_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DART_API_KEY", "fromenv")
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
    s = load_settings(None, db_path=tmp_path / "x.db")
    assert s.dart_api_key == "fromenv" and s.alphavantage_api_key is None
    assert s.db_path == tmp_path / "x.db"


def test_is_frozen_default_false():
    assert is_frozen() is False
