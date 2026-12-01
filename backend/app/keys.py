from typing import Protocol

from app.config import Settings

KEY_NAMES = ("dart", "alphavantage")

_SAVE_FAIL = "이 컴퓨터의 보안 저장소를 사용할 수 없어 키를 저장하지 못했습니다."


class KeyStoreError(Exception):
    """Message is user-facing Korean text and never contains a key value."""


class KeyStore(Protocol):
    def get(self, name: str) -> str | None: ...

    def set(self, name: str, value: str) -> None: ...

    def delete(self, name: str) -> None: ...


class MemoryKeyStore:
    def __init__(self, fail: bool = False):
        self._data: dict[str, str] = {}
        self.fail = fail

    def get(self, name: str) -> str | None:
        return self._data.get(name)

    def set(self, name: str, value: str) -> None:
        if self.fail:
            raise KeyStoreError(_SAVE_FAIL)
        self._data[name] = value

    def delete(self, name: str) -> None:
        if self.fail:
            raise KeyStoreError(_SAVE_FAIL)
        self._data.pop(name, None)


class KeyringStore:
    """OS credential store (macOS Keychain, Windows Credential Manager, ...)."""

    def __init__(self, service: str = "StockIndicatorCharts"):
        self._service = service

    def get(self, name: str) -> str | None:
        try:
            import keyring

            return keyring.get_password(self._service, name) or None
        except Exception:
            return None

    def set(self, name: str, value: str) -> None:
        try:
            import keyring

            keyring.set_password(self._service, name, value)
        except Exception:
            raise KeyStoreError(_SAVE_FAIL) from None

    def delete(self, name: str) -> None:
        try:
            import keyring
            import keyring.errors

            try:
                keyring.delete_password(self._service, name)
            except keyring.errors.PasswordDeleteError:
                pass  # nothing stored: not an error
        except Exception:
            raise KeyStoreError(_SAVE_FAIL) from None


def resolve_keys(settings: Settings, store: KeyStore) -> dict[str, str | None]:
    fallback = {"dart": settings.dart_api_key, "alphavantage": settings.alphavantage_api_key}
    return {name: store.get(name) or fallback[name] for name in KEY_NAMES}
