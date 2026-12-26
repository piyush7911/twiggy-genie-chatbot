import asyncio
import os
import socket
import tempfile
import time

import pgserver
import pytest
import uvicorn
from alembic import command
from alembic.config import Config

# Set both URLs before importing application modules. Never migrate a developer database.
directory = tempfile.TemporaryDirectory(dir="/tmp")
postgres = pgserver.get_server(directory.name)
os.environ["DIRECT_DATABASE_URL"] = os.environ["DATABASE_URL"] = postgres.get_uri()
if os.getenv("TWIGGY_LIVE") != "1":
    os.environ["OPENAI_API_KEY"] = ""
os.environ["PUBLIC_ORIGIN"] = "https://testserver"
from app.db.seed import engine, seed
from app.main import app
from app.settings import settings
from fastapi.testclient import TestClient


@pytest.fixture(scope="session")
def client():
    command.upgrade(Config("alembic.ini"), "head")

    async def bootstrap():
        await seed()
        await engine.dispose()

    asyncio.run(bootstrap())
    with TestClient(app, base_url="https://testserver") as http:
        yield http
    postgres.cleanup()
    directory.cleanup()


@pytest.fixture
def token(client):
    def create(**changes):
        profile = {"city": "Bengaluru", "diet": "veg", "allergens": [], **changes}
        response = client.post("/api/eval/token", json=profile)
        assert response.status_code == 200, response.text
        return {"Authorization": "Bearer " + response.json()["token"]}

    return create


@pytest.fixture
def loopback(client, monkeypatch):
    # Serve the same ASGI application on the TestClient loop so the pool is shared.
    from app.main import app

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        monkeypatch.setattr(settings, "port", sock.getsockname()[1])
        server = uvicorn.Server(
            uvicorn.Config(app, lifespan="off", log_level="error", ws="none")
        )
        future = client.portal.start_task_soon(server.serve, [sock])
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.01)
        assert server.started
        yield
        server.should_exit = True
        future.result(timeout=5)


@pytest.fixture(autouse=True)
def isolate_rate_windows(request):
    # A scenario can test real throttling without consuming another test's allowance.
    if "client" in request.fixturenames:
        from app.db.models import Quota
        from app.db.session import sessions
        from sqlalchemy import delete

        http = request.getfixturevalue("client")

        async def reset():
            async with sessions.begin() as db:
                await db.execute(delete(Quota))

        http.portal.call(reset)
        http.cookies.clear()
