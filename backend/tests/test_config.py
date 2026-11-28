from app.config import load_settings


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
