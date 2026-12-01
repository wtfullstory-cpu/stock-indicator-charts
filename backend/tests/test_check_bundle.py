import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_bundle  # noqa: E402

SECRET = b"SECRETVALUE123"


def test_clean(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"nothing here")
    assert check_bundle.check(tmp_path, [SECRET]) == []


def test_reports_env_db_and_secret(tmp_path):
    (tmp_path / ".env").write_text("x")
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / ".env.local").write_text("x")
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "stocks.db").write_bytes(b"x")
    (tmp_path / "bin.dat").write_bytes(b"\x00\x01" + SECRET + b"\xff")
    problems = check_bundle.check(tmp_path, [SECRET])
    joined = "\n".join(problems)
    for rel in (".env", str(Path("x") / ".env.local"), str(Path("a") / "stocks.db"), "bin.dat"):
        assert rel in joined
    assert len(problems) == 4
    assert SECRET.decode() not in joined


def test_short_secret_ignored(tmp_path):
    (tmp_path / "f").write_bytes(b"abc1234 abc")
    assert check_bundle.check(tmp_path, [b"abc1234"]) == []
