"""Serve the production web build against a disposable database for Playwright."""

import asyncio
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pgserver
import uvicorn
from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def _install_playwright_test_model() -> None:
    """Install a deterministic zero-cost SDK model so browser E2E tests exercise chat & MCP."""
    from agents import Usage
    from agents.models.interface import Model, ModelResponse
    from app.genie.llm import set_test_model
    from openai.types.responses import (
        ResponseFunctionToolCall,
        ResponseOutputMessage,
        ResponseOutputText,
    )

    def _msg(text: str) -> ModelResponse:
        return ModelResponse(
            output=[
                ResponseOutputMessage(
                    id="msg_" + uuid4().hex[:8],
                    content=[ResponseOutputText(annotations=[], text=text, type="output_text")],
                    role="assistant",
                    status="completed",
                    type="message",
                )
            ],
            usage=Usage(),
            response_id="resp_" + uuid4().hex[:8],
        )

    def _call(name: str, **arguments) -> ModelResponse:
        return ModelResponse(
            output=[
                ResponseFunctionToolCall(
                    id="fc_" + uuid4().hex[:8],
                    call_id="call_" + uuid4().hex[:8],
                    name=name,
                    arguments=json.dumps(arguments),
                    type="function_call",
                    status="completed",
                )
            ],
            usage=Usage(),
            response_id="resp_" + uuid4().hex[:8],
        )

    class PlaywrightAgentModel(Model):
        async def get_response(
            self,
            system_instructions,
            input,
            model_settings,
            tools,
            output_schema,
            handoffs,
            tracing,
            *,
            previous_response_id,
            conversation_id,
            prompt,
        ) -> ModelResponse:
            sys_text = system_instructions or ""
            items = (
                list(input)
                if not isinstance(input, str)
                else [{"role": "user", "content": input}]
            )
            has_out = any(
                isinstance(i, dict) and i.get("type") == "function_call_output" for i in items
            )
            last_user = next(
                (
                    str(i.get("content", ""))
                    for i in reversed(items)
                    if isinstance(i, dict) and i.get("role") == "user"
                ),
                "",
            )
            low = last_user.casefold()

            if "Catalog Discovery & Meal Planning Subagent" in sys_text:
                if has_out:
                    return _msg("Found matching dishes.")
                if "14" in low:
                    return _call(
                        "mcp_search_restaurants", query="dosa", quantity=14, result_limit=3
                    )
                if "spicy" in low:
                    return _call(
                        "mcp_search_restaurants",
                        min_spice=4,
                        max_total_inr=350,
                        strict_under=True,
                        result_limit=3,
                    )
                return _call("mcp_search_restaurants", query="dosa", result_limit=3)

            if "Cart & Session Limits Subagent" in sys_text:
                if has_out:
                    return _msg("Updated your cart.")
                # Extract dish ID like "(D0001)" from "Add Masala Dosa (D0001) to my cart"
                dish_id = ""
                if "(d" in low and ")" in low:
                    start = low.rfind("(d") + 1
                    end = low.find(")", start)
                    if end > start:
                        dish_id = last_user[start:end]
                qty = 1
                marker = "### Live Session Working Memory\n"
                if marker in sys_text:
                    mem = json.loads(sys_text.split(marker, 1)[1].splitlines()[0])
                    for opt in mem.get("displayed_options") or []:
                        if opt.get("dish_id") == dish_id:
                            qty = int(opt.get("requested_quantity", 1))
                            break
                return _call(
                    "mcp_add_or_edit_cart",
                    operation="add",
                    dish_id=dish_id or "D0001",
                    quantity=qty,
                )

            if has_out:
                return _msg("Here are your options.")
            if low.startswith("add ") and "(" in low:
                return _call("delegate_cart_agent", input=last_user)
            return _call("delegate_catalog_agent", input=last_user)

        def stream_response(self, *args, **kwargs):
            raise NotImplementedError

    set_test_model(PlaywrightAgentModel())


def _serve_disposable(directory: Path) -> None:
    os.chdir(ROOT)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    postgres = pgserver.get_server(directory)
    try:
        os.environ["DATABASE_URL"] = os.environ["DIRECT_DATABASE_URL"] = postgres.get_uri()
        command.upgrade(Config("alembic.ini"), "head")
        from app.db.seed import engine, seed
        from app.settings import settings

        async def bootstrap():
            await seed()
            await engine.dispose()

        asyncio.run(bootstrap())
        _install_playwright_test_model()
        uvicorn.run("app.main:app", host="127.0.0.1", port=settings.port)
    finally:
        postgres.cleanup()


if __name__ == "__main__":
    os.environ.update(
        PORT="8147",
        PUBLIC_ORIGIN="http://localhost:8147",
        OPENAI_API_KEY="",
    )
    with TemporaryDirectory(dir="/tmp") as folder:
        _serve_disposable(Path(folder))
