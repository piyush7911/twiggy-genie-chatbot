"""Shared helpers and scripted OpenAI Agents SDK Model for offline multi-agent tests."""

import json
from collections.abc import Callable
from uuid import uuid4

from agents import Usage
from agents.models.interface import Model, ModelResponse
from app.settings import settings
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)


def text_msg(text: str) -> ModelResponse:
    return ModelResponse(
        output=[
            ResponseOutputMessage(
                id="msg_" + uuid4().hex[:8],
                content=[
                    ResponseOutputText(
                        annotations=[],
                        text=text,
                        type="output_text",
                    )
                ],
                role="assistant",
                status="completed",
                type="message",
            )
        ],
        usage=Usage(),
        response_id="resp_" + uuid4().hex[:8],
    )


def tool_call(name: str, **arguments) -> ModelResponse:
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


class ScriptedAgentModel(Model):
    """Deterministic OpenAI Agents SDK Model for zero-cost multi-agent tests."""

    def __init__(self, handler: Callable[[str, list, list], ModelResponse]):
        self.handler = handler
        self.calls: list[tuple[str, list]] = []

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
            list(input) if not isinstance(input, str) else [{"role": "user", "content": input}]
        )
        self.calls.append((sys_text.splitlines()[0][:80], items))
        return self.handler(sys_text, items, tools)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


def agent_role(system_instructions: str) -> str:
    if "Catalog Discovery & Meal Planning Subagent" in system_instructions:
        return "catalog"
    if "Cart & Session Limits Subagent" in system_instructions:
        return "cart"
    if "Checkout, Orders & Preference Memory Subagent" in system_instructions:
        return "order"
    if "Food Safety & Allergen Guardrail Subagent" in system_instructions:
        return "safety"
    return "orchestrator"


def conversation(client, profile):
    """Sign up an isolated browser user and return a turn-sending helper."""
    client.cookies.clear()
    account = dict(email=uuid4().hex + "@example.org", password=uuid4().hex, profile=profile)
    response = client.post("/api/auth/signup", json=account)
    assert response.status_code == 200, response.text
    headers = {
        "origin": settings.public_origin,
        "x-csrf-token": response.json()["csrf_token"],
    }
    state = {}

    def send(**event):
        data = dict(
            conversation_id=state.get("id"),
            client_turn_id=uuid4().hex,
            expected_revision=state.get("revision", 0),
            **event,
        )
        reply = client.post("/api/chat/turns", headers=headers, json=data)
        assert reply.status_code == 200, reply.text
        events = [json.loads(s[6:]) for s in reply.text.splitlines() if s.startswith("data: ")]
        cid = events[0]["payload"]["conversation_id"]
        assert events[-1]["type"] == "turn.finished", events[-1]
        state.clear()
        state.update(client.get("/api/chat/" + cid, headers=headers).json())
        return state.copy()

    return send
