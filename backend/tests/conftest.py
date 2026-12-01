import keyring
import pytest


class RealKeychainAccess(BaseException):
    """BaseException so `except Exception` in the code under test cannot swallow it."""


@pytest.fixture(autouse=True)
def _no_real_keychain(monkeypatch):
    def blocked(*args, **kwargs):
        raise RealKeychainAccess("a test tried to use the real OS keychain; inject MemoryKeyStore")

    for name in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, name, blocked)
