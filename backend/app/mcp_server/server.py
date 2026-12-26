import inspect
import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.auth.security import authenticate, digest
from app.commerce.errors import Rejected, require
from app.commerce.service import TOOLS, execute
from app.db.session import sessions
from app.settings import settings

server = MCPServer("Twiggy Genie", log_level="WARNING")
APP_URI = "ui://twiggy-genie/app.html"
APP_MIME = "text/html;profile=mcp-app"
UI_META = {"ui": {"resourceUri": APP_URI}}
UI_HTML_PATH = Path(__file__).resolve().parent / "ui" / "mcp-app.html"


@lru_cache(maxsize=1)
def _load_app_html() -> str:
    return UI_HTML_PATH.read_text(encoding="utf-8")


@server.resource(
    APP_URI,
    name="Twiggy Genie UI",
    description="Interactive Twiggy Genie cards for restaurants, menus, cart, preview, and live order tracking.",
    mime_type=APP_MIME,
    meta={"ui": {"prefersBorder": True}},
)
def twiggy_app_ui() -> str:
    return _load_app_html()


descriptions = {
    "search_restaurants": "Find open restaurants with eligible dishes. Prices are in paise, input budgets in rupees.",
    "get_menu": "Read a restaurant's filtered menu, including its open status.",
    "view_cart": "Refresh cart version, items, totals and blocking reasons.",
    "add_to_cart": "Apply a versioned cart edit. Use restrict for new constraints before editing.",
    "preview_order": "Validate cart and issue a five-minute quote for review.",
    "place_order": "After explicit approval, submit a quote. Above INR 2000 ask again before submitting the challenge.",
    "track_order": "Track one owned order by order ID or confirmation ID.",
    "cancel_order": "Cancel an owned order before preparation begins.",
}


def register(name, inputs, output):
    # Derive flat MCP arguments from the same contracts used by FastAPI.
    async def tool(ctx: Context, **kwargs):
        try:
            return await execute(
                ctx.request_context.request.state.key,
                name,
                ctx.request_context.params.get("arguments") or {},
            )
        except (Rejected, ValidationError) as exc:
            payload = (
                exc.payload
                if isinstance(exc, Rejected)
                else Rejected("INVALID_REQUEST").payload
            )
            return CallToolResult(
                is_error=True,
                content=[TextContent(type="text", text=json.dumps(payload))],
            )

    tool.__name__ = name
    context = inspect.Parameter(
        "ctx", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=Context
    )
    parameters = []
    for key, field in inputs.model_fields.items():
        default = (
            inspect.Parameter.empty
            if field.is_required()
            else field.get_default(call_default_factory=True)
        )
        parameters.append(
            inspect.Parameter(
                key,
                inspect.Parameter.KEYWORD_ONLY,
                annotation=field.rebuild_annotation(),
                default=default,
            )
        )
    tool.__signature__ = inspect.Signature([context, *parameters], return_annotation=output)
    server.tool(name=name, description=descriptions[name], meta=UI_META)(tool)


for name, (inputs, output) in TOOLS.items():
    register(name, inputs, output)

security = TransportSecuritySettings(
    enable_dns_rebinding_protection=True,
    allowed_hosts=[
        "localhost:*",
        "127.0.0.1:*",
        urlsplit(settings.public_origin).netloc,
    ],
    allowed_origins=[settings.public_origin],
)
transport = server.streamable_http_app(
    stateless_http=True, json_response=True, transport_security=security
)


async def authenticated_mcp(scope, receive, send):
    if scope["type"] != "http":
        return await transport(scope, receive, send)
    request = Request(scope, receive)
    if request.url.path != "/mcp":
        return await JSONResponse({"detail": "Not found"}, 404)(scope, receive, send)
    try:
        header = request.headers.get("authorization", "")
        require(header.lower().startswith("bearer "), "UNAUTHORIZED", 401)
        request.state.key = digest(header[7:])
        async with sessions() as db:
            _, credential = await authenticate(db, request.state.key)
            require(credential.kind != "session", "FORBIDDEN", 403)
    except Rejected as exc:
        return await JSONResponse(
            exc.payload, exc.status, headers={"WWW-Authenticate": "Bearer"}
        )(scope, receive, send)
    await transport(scope, receive, send)
