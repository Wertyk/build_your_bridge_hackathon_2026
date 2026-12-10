import asyncio
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from countersign.bootstrap import build_app

INDEX = "<html><title>Countersign</title></html>"


@pytest.fixture
def app(tmp_path: Path) -> FastAPI:
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("export {};", encoding="utf-8")
    (tmp_path / "index.html").write_text(INDEX, encoding="utf-8")
    return build_app(web_dist=tmp_path)


def request(app: FastAPI, method: str, path: str) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path)

    return asyncio.run(send())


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
