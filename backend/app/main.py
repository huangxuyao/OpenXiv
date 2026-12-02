from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.convertors import PathConvertor, register_url_convertor

from .config import DATA_DIR, SettingsStore
from .db import Library
from .routers import ai, archive, collections, discover, papers, settings
from .services.discovery import Discovery


class FrontendPath(PathConvertor):
    # Leave API matching (including 404 and 405 responses) entirely to FastAPI.
    regex = r"(?!(?:api|assets|fonts|pdf-assets)(?:/|$)).*"


register_url_convertor("openxiv_view", FrontendPath())
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(data_dir: Path = DATA_DIR, *, frontend_dist: Path = FRONTEND_DIST) -> FastAPI:
    directory = Path(data_dir).resolve()

    @asynccontextmanager
    async def lifespan(app):
        app.state.library.initialize()
        app.state.settings.initialize()
        yield

    app = FastAPI(title="OpenXiv", lifespan=lifespan)
    app.state.library = Library(directory)
    app.state.settings = SettingsStore(directory)
    app.state.discovery = Discovery(directory)
    app.add_middleware(CORSMiddleware,
                       allow_origins=["http://localhost:5178", "http://127.0.0.1:5178"],
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["*"],
                       expose_headers=["Content-Range", "Accept-Ranges", "Content-Disposition"])
    for routes in (settings, collections, discover, papers, ai, archive):
        app.include_router(routes.router, prefix="/api")

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    index = frontend_dist / "index.html"
    if index.is_file():
        for folder in ("assets", "fonts", "pdf-assets"):
            directory = frontend_dist / folder
            if directory.is_dir():
                app.mount("/" + folder, StaticFiles(directory=directory), name=folder)

        @app.api_route("/favicon.svg", methods=["GET", "HEAD"], include_in_schema=False)
        def favicon():
            icon = frontend_dist / "favicon.svg"
            if not icon.is_file():
                raise HTTPException(404)
            return FileResponse(icon, media_type="image/svg+xml")

        @app.api_route("/{view:openxiv_view}", methods=["GET", "HEAD"], include_in_schema=False)
        def frontend(view: str):
            return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
