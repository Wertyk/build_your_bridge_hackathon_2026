import asyncio
import os
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import httpx

from countersign.entrypoints.app import create_app


def test_replay_startup_does_not_import_qr_libraries(tmp_path: Path) -> None:
    code = dedent("""
        import asyncio
        import sys

        from countersign.entrypoints.app import create_app

        async def start():
            app = create_app()
            async with app.router.lifespan_context(app):
                imported = {'cv2', 'numpy', 'pypdfium2'} & sys.modules.keys()
                assert not imported, f'QR libraries imported at startup: {sorted(imported)}'

        asyncio.run(start())
        """)
    env = dict(os.environ, COUNTERSIGN_MODE="replay", DB_PATH=str(tmp_path / "replay.sqlite3"))
    result = subprocess.run(
        [sys.executable, "-c", code], check=False, env=env, capture_output=True, text=True
    )

    assert result.returncode == 0, result.stderr


def test_healthz() -> None:
    async def get_health() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.get("/healthz")

    response = asyncio.run(get_health())

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
