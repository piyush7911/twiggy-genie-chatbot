import json

import httpx2
from mcp.client import Client

from app.commerce.errors import Rejected
from app.settings import settings


class Bearer(httpx2.Auth):
    def __init__(self, token):
        self.token = token

    def auth_flow(self, request):
        request.headers["Authorization"] = "Bearer " + self.token
        yield request


def connect(token):
    return Client(
        f"http://127.0.0.1:{settings.port}/mcp",
        auth=Bearer(token),
        read_timeout_seconds=10,
    )


async def call(client, name, **args):
    result = await client.call_tool(name, args)
    if result.is_error:
        try:
            code = json.loads(result.content[0].text)["code"]
        except (AttributeError, ValueError, KeyError, IndexError, TypeError):
            code = "TOOL_REJECTED"
        raise Rejected(code)
    return result.structured_content
