"""Build the desktop bundle: frontend, PyInstaller onedir app, zip, and secret check."""
import os
import platform
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
FRONTEND = REPO / "frontend"
BUILD = BACKEND / "build"
DIST = BUILD / "dist"
NAME = "StockIndicatorCharts"

EXCLUDES = ["tkinter", "matplotlib", "pytest", "IPython", "pykrx", "PIL.ImageTk"]


def run(cmd: list[str], cwd: Path) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def npm() -> str:
    return "npm.cmd" if sys.platform == "win32" else "npm"


def build_frontend() -> Path:
    run([npm(), "ci"], FRONTEND)
    run([npm(), "run", "build"], FRONTEND)
    dist = FRONTEND / "dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("frontend build produced no index.html")
    return dist


def pyinstaller_args(web: Path) -> list[str]:
    args = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--onedir", "--windowed", "--name", NAME,
        "--distpath", str(DIST), "--workpath", str(BUILD / "work"), "--specpath", str(BUILD),
        "--paths", str(BACKEND),
        "--add-data", f"{web}{os.pathsep}web",
        "--collect-all", "keyring",
        "--collect-all", "yfinance",
        "--collect-data", "certifi",
        "--collect-data", "tzdata",
        "--collect-submodules", "uvicorn",
        "--collect-submodules", "app",
    ]
    for mod in EXCLUDES:
        args += ["--exclude-module", mod]
    args.append(str(BACKEND / "app" / "launcher.py"))
    return args


def platform_tag() -> str:
    if sys.platform == "darwin":
        return "macos-arm64" if platform.machine() == "arm64" else "macos-x64"
    if sys.platform == "win32":
        return "windows-x64"
    return "linux-x64"


def version() -> str:
    sys.path.insert(0, str(BACKEND))
    from app import __version__

    return __version__


def zip_dir(src: Path, target: Path) -> None:
    """Zip src's children; on macOS use ditto to keep symlinks and signatures intact."""
    if target.exists():
        target.unlink()
    if sys.platform == "darwin":
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(src), str(target)], check=True)
        return
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                z.write(p, Path(src.name) / p.relative_to(src))


def main() -> int:
    web = build_frontend()
    if BUILD.exists():
        shutil.rmtree(BUILD)
    BUILD.mkdir(parents=True)
    run(pyinstaller_args(web), BACKEND)

    if sys.platform == "darwin":
        app = DIST / f"{NAME}.app"
        run(["codesign", "--force", "--deep", "-s", "-", str(app)], BACKEND)
        payload = app
        # PyInstaller also leaves a bare onedir folder next to the .app; drop it.
        shutil.rmtree(DIST / NAME, ignore_errors=True)
    else:
        payload = DIST / NAME

    run([sys.executable, str(BACKEND / "scripts" / "check_bundle.py"), str(DIST)], BACKEND)

    zip_path = BUILD / f"{NAME}-{version()}-{platform_tag()}.zip"
    zip_dir(payload, zip_path)
    print(f"{zip_path} ({zip_path.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
