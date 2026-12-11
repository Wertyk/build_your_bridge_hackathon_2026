import asyncio
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from countersign.bootstrap import build_app

INDEX = "<html><title>Countersign</title></html>"
LANDING_INDEX = "<html><title>Countersign Landing</title></html>"


@pytest.fixture
def app(tmp_path: Path) -> FastAPI:
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "assets" / "app.js").write_text("export {};", encoding="utf-8")
    (web / "index.html").write_text(INDEX, encoding="utf-8")

    landing = tmp_path / "landing"
    files = {
        "index.html": LANDING_INDEX.encode(),
        "styles/landing.css": b"body {}",
        "fonts/public-sans.woff2": b"font",
        "images/screens/verdict.png": b"image",
        ".hallmark/report.txt": b"hidden",
        "images/.draft/verdict.png": b"hidden",
        "api/not-found": b"reserved",
    }
    for name, content in files.items():
        path = landing / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return build_app(web_dist=web, landing_dir=landing)


def request(app: FastAPI, method: str, path: str) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path)

    return asyncio.run(send())


@pytest.mark.parametrize(
    ("path", "media_type", "content"),
    [
        ("/", "text/html", LANDING_INDEX.encode()),
        ("/styles/landing.css", "text/css", b"body {}"),
        ("/fonts/public-sans.woff2", "font/woff2", b"font"),
        ("/images/screens/verdict.png", "image/png", b"image"),
    ],
)
def test_serves_landing_files(app: FastAPI, path: str, media_type: str, content: bytes) -> None:
    response = request(app, "GET", path)

    assert response.status_code == 200
    assert response.headers["content-type"].split(";", 1)[0] == media_type
    assert response.content == content


@pytest.mark.parametrize("path", ["/.hallmark/report.txt", "/images/%2edraft/verdict.png"])
def test_landing_does_not_serve_hidden_files(app: FastAPI, path: str) -> None:
    assert request(app, "GET", path).status_code == 404


def test_application_routes_keep_priority(app: FastAPI) -> None:
    meta = request(app, "GET", "/api/meta")
    assert meta.status_code == 200
    assert meta.json()["network"] == "testnet"

    health = request(app, "GET", "/healthz")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    for provider in ("gaian", "fystack"):
        path = f"/webhooks/{provider}"
        webhook = request(app, "POST", path)
        assert webhook.status_code == 503
        assert webhook.json()["detail"] == "webhook not configured"

        redirected = request(app, "POST", f"{path}/")
        assert redirected.status_code == 307
        assert redirected.headers["location"] == f"http://testserver{path}"


@pytest.mark.parametrize("directory_exists", [False, True])
def test_missing_landing_redirects_to_app(tmp_path: Path, directory_exists: bool) -> None:
    landing = tmp_path / "landing"
    if directory_exists:
        landing.mkdir()
    app = build_app(web_dist=tmp_path / "dist", landing_dir=landing)

    response = request(app, "GET", "/")

    assert response.status_code == 307
    assert response.headers["location"] == "/app/"


@pytest.mark.parametrize("path", ["/app", "/app/", "/app/payouts/example"])
def test_serves_spa_entry_point(app: FastAPI, path: str) -> None:
    response = request(app, "GET", path)

    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers["content-type"].startswith("text/html")


def test_serves_built_assets(app: FastAPI) -> None:
    response = request(app, "GET", "/app/assets/app.js")

    assert response.status_code == 200
    assert response.text == "export {};"
    assert "javascript" in response.headers["content-type"]
    assert request(app, "GET", "/app/assets/missing.js").status_code == 404


@pytest.mark.parametrize("dist_exists", [False, True])
def test_missing_build_returns_a_clear_404(tmp_path: Path, dist_exists: bool) -> None:
    dist = tmp_path / "dist"
    if dist_exists:
        dist.mkdir()
    app = build_app(web_dist=dist)
    response = request(app, "GET", "/app")

    assert response.status_code == 404
    assert "npm run build" in response.json()["detail"]
    assert request(app, "GET", "/healthz").status_code == 200


def test_spa_fallback_is_read_only_and_scoped_to_app(app: FastAPI) -> None:
    assert request(app, "POST", "/app/payouts/example").status_code == 405
    assert request(app, "HEAD", "/app").status_code == 200
    assert request(app, "GET", "/api/not-found").status_code == 404
