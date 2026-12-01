"""Fail if a built bundle contains secrets, .env files or databases. Never prints secret values."""
import sys
from pathlib import Path

MIN_SECRET_LEN = 8


def check(root: Path, secrets: list[bytes]) -> list[str]:
    root = Path(root)
    needles = [s for s in secrets if len(s) >= MIN_SECRET_LEN]
    problems: list[str] = []
    for path in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink()):
        rel = path.relative_to(root)
        name = path.name
        if name == ".env" or name.startswith(".env."):
            problems.append(f"{rel}: env file")
        elif name.endswith(".db"):
            problems.append(f"{rel}: database file")
        else:
            try:
                if needles and _contains(path, needles):
                    problems.append(f"{rel}: contains a secret value")
            except OSError:
                problems.append(f"{rel}: unreadable")
    return problems


def _contains(path: Path, needles: list[bytes]) -> bool:
    keep = max(len(n) for n in needles) - 1
    tail = b""
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            data = tail + chunk
            if any(n in data for n in needles):
                return True
            tail = data[-keep:] if keep else b""
    return False


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_bundle.py <dir>")
        return 2
    target = Path(argv[1])
    if not target.is_dir():
        print(f"not a directory: {target}")
        return 1
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.config import get_settings

    s = get_settings()
    values = [v for v in (s.dart_api_key, s.alphavantage_api_key, s.sec_contact_email) if v]
    problems = check(Path(argv[1]), [v.encode() for v in values])
    print(f"checked {len(values)} secret value(s) against {argv[1]}")
    for p in problems:
        print(f"PROBLEM {p}")
    print(f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
