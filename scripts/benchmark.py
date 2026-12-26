"""Measure local HTTP performance with isolated throwaway accounts and PostgreSQL."""

import asyncio
import os
import socket
import sys
import tempfile
import time
from pathlib import Path
from statistics import median, quantiles

import httpx
import pgserver
import uvicorn
from alembic import command
from alembic.config import Config


async def run():
    from app.db.seed import seed
    from app.main import app
    from app.settings import settings

    await seed()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        settings.port = port
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", ws="none"))
        worker = asyncio.create_task(server.serve([sock]))
        try:
            while not server.started:
                if worker.done():
                    raise RuntimeError("Startup failed")
                await asyncio.sleep(0.02)
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}", timeout=25
            ) as client:

                async def identity():
                    resp = await client.post(
                        "/api/eval/token",
                        json={"city": "Bengaluru", "allergens": [], "diet": "veg"},
                    )
                    resp.raise_for_status()
                    return {"Authorization": "Bearer " + resp.json()["token"]}

                headers = await asyncio.gather(*(identity() for _ in range(20)))

                async def measure(header, route):
                    start = time.perf_counter()
                    response = await client.get(route, headers=header)
                    response.raise_for_status()
                    return 1000 * (time.perf_counter() - start)

                for route in (
                    "/api/cart",
                    "/api/restaurants/R001/menu",
                    "/api/restaurants?query=dosa&limit=3",
                ):
                    timings = []
                    for _ in range(5):
                        timings.extend(
                            await asyncio.gather(*(measure(h, route) for h in headers))
                        )
                    print(
                        route,
                        len(timings),
                        f"requests, median {median(timings):.1f} ms, p95 {quantiles(timings, n=20)[18]:.1f} ms",
                        flush=True,
                    )
        finally:
            server.should_exit = True
            await worker


def main():
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    sys.path.insert(0, str(root / "backend"))
    with tempfile.TemporaryDirectory(dir="/tmp") as path:
        postgres = pgserver.get_server(path)
        try:
            os.environ["DATABASE_URL"] = os.environ["DIRECT_DATABASE_URL"] = postgres.get_uri()
            os.environ["OPENAI_API_KEY"] = ""
            command.upgrade(Config("alembic.ini"), "head")
            asyncio.run(run())
        finally:
            postgres.cleanup()


if __name__ == "__main__":
    main()
