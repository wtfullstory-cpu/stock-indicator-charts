import sys
import tomllib
import types
from pathlib import Path

import pytest

import app
from app.config import Settings
from app.keys import KEY_NAMES, KeyringStore, KeyStoreError, MemoryKeyStore, resolve_keys

SAVE_FAIL = "이 컴퓨터의 보안 저장소를 사용할 수 없어 키를 저장하지 못했습니다."


def settings(dart=None, av=None):
    return Settings(dart, av, None, Path("x.db"))


def test_key_names():
    assert KEY_NAMES == ("dart", "alphavantage")


def test_memory_store_roundtrip():
    s = MemoryKeyStore()
    assert s.get("dart") is None
    s.set("dart", "abc")
    assert s.get("dart") == "abc"
    s.delete("dart")
    assert s.get("dart") is None
    s.delete("dart")  # deleting a missing key is fine


def test_memory_store_fail_flag():
    s = MemoryKeyStore(fail=True)
    with pytest.raises(KeyStoreError):
        s.set("dart", "abc")
    with pytest.raises(KeyStoreError):
        s.delete("dart")
    assert s.get("dart") is None


def test_resolve_prefers_stored_then_settings_then_none():
    s = MemoryKeyStore()
    s.set("dart", "stored")
    assert resolve_keys(settings("env-d", "env-a"), s) == {"dart": "stored", "alphavantage": "env-a"}
    assert resolve_keys(settings(), MemoryKeyStore()) == {"dart": None, "alphavantage": None}


class FakeErrors:
    class PasswordDeleteError(Exception):
        pass


def fake_keyring(**funcs):
    mod = types.ModuleType("keyring")
    mod.errors = FakeErrors
    for k, v in funcs.items():
        setattr(mod, k, v)
    return mod


def boom(*a, **k):
    raise RuntimeError("no backend")


def test_keyring_store_failures(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "keyring",
        fake_keyring(get_password=boom, set_password=boom, delete_password=boom),
    )
    store = KeyringStore()
    assert store.get("dart") is None
    with pytest.raises(KeyStoreError) as e:
        store.set("dart", "abc")
    assert str(e.value) == SAVE_FAIL
    assert "abc" not in str(e.value)
    with pytest.raises(KeyStoreError) as e:
        store.delete("dart")
    assert str(e.value) == SAVE_FAIL


def test_keyring_delete_missing_key_is_not_an_error(monkeypatch):
    def missing(*a, **k):
        raise FakeErrors.PasswordDeleteError("not found")

    monkeypatch.setitem(sys.modules, "keyring", fake_keyring(delete_password=missing))
    KeyringStore().delete("dart")


def test_keyring_store_uses_service_name(monkeypatch):
    calls = []

    class Fake:
        def get_password(self, service, name):
            calls.append(("get", service, name))
            return "v"

        def set_password(self, service, name, value):
            calls.append(("set", service, name))

        def delete_password(self, service, name):
            calls.append(("del", service, name))

    monkeypatch.setitem(sys.modules, "keyring", Fake())
    store = KeyringStore()
    assert store.get("dart") == "v"
    store.set("dart", "v")
    store.delete("dart")
    assert {c[1] for c in calls} == {"StockIndicatorCharts"}


def test_version_matches_pyproject():
    path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    assert app.__version__ == tomllib.loads(path.read_text())["project"]["version"]
