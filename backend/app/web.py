from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse


def mount_web(app: FastAPI, static_dir: Path) -> None:
    """Serve the built frontend. Must be called after the API routes are registered."""
    root = static_dir.resolve()
    index = root / "index.html"

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def serve(request: Request, full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if request.method not in ("GET", "HEAD"):
            return JSONResponse({"detail": "Method Not Allowed"}, status_code=405)
        rel = full_path
        if rel:
            try:
                candidate = (root / rel).resolve()
            except (OSError, ValueError):
                candidate = None
            if (
                candidate is not None
                and candidate.is_relative_to(root)
                and candidate.is_file()
            ):
                return FileResponse(candidate)
        if index.is_file():
            return FileResponse(index)
        return JSONResponse({"detail": "Not Found"}, status_code=404)
