"""Observability metrics summary and in-chat turn feedback endpoints."""

import math
import statistics
from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.auth.security import principal
from app.commerce.contracts import Contract
from app.commerce.errors import require
from app.db.models import TurnTrace
from app.db.session import sessions

from .identity import browser

router = APIRouter(prefix="/api")


class FeedbackBody(Contract):
    feedback: Literal["up", "down"] | None = None


@router.post("/chat/{cid}/turns/{turn_id}/feedback")
async def save_feedback(cid: str, turn_id: str, body: FeedbackBody, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        trace = await db.scalar(
            select(TurnTrace).where(
                TurnTrace.owner == user.id,
                TurnTrace.thread == cid,
                TurnTrace.turn_id == turn_id,
            )
        )
        require(trace is not None, "NOT_FOUND", 404)
        trace.feedback = body.feedback
        return {"turn_id": turn_id, "feedback": trace.feedback}


@router.get("/metrics")
async def observability_metrics(key=Depends(principal)):
    async with sessions() as db:
        user, _ = await browser(db, key)
        rows = (
            await db.scalars(
                select(TurnTrace)
                .where(TurnTrace.owner == user.id)
                .order_by(TurnTrace.created.desc())
                .limit(200)
            )
        ).all()
    if not rows:
        return {
            "total_turns": 0,
            "p50_latency_ms": 0,
            "p95_latency_ms": 0,
            "avg_cost_usd": 0.0,
            "total_tokens": 0,
            "tool_failure_rate": 0.0,
            "cutoff_count": 0,
            "avg_faithfulness": 1.0,
            "feedback_counts": {"up": 0, "down": 0},
            "recent_traces": [],
        }
    latencies = sorted(r.latency_ms for r in rows)
    costs = [r.cost_usd for r in rows]
    faithfulness_scores = [float((r.data or {}).get("faithfulness_score", 1.0)) for r in rows]
    return {
        "total_turns": len(rows),
        "p50_latency_ms": round(statistics.median(latencies), 1),
        "p95_latency_ms": latencies[math.ceil(0.95 * len(latencies)) - 1],
        "avg_cost_usd": round(sum(costs) / len(rows), 6),
        "total_tokens": sum(r.prompt_tokens + r.completion_tokens for r in rows),
        "tool_failure_rate": round(sum(1 for r in rows if r.tool_failures > 0) / len(rows), 4),
        "cutoff_count": sum(1 for r in rows if r.cutoff_hit),
        "avg_faithfulness": round(sum(faithfulness_scores) / len(rows), 4),
        "feedback_counts": {
            "up": sum(1 for r in rows if r.feedback == "up"),
            "down": sum(1 for r in rows if r.feedback == "down"),
        },
        "recent_traces": [
            {
                "turn_id": r.turn_id,
                "latency_ms": r.latency_ms,
                "llm_calls": r.llm_calls,
                "prompt_tokens": r.prompt_tokens,
                "completion_tokens": r.completion_tokens,
                "cost_usd": r.cost_usd,
                "cutoff_hit": r.cutoff_hit,
                "feedback": r.feedback,
                "faithfulness_score": (r.data or {}).get("faithfulness_score", 1.0),
                "subagents": (r.data or {}).get("subagents") or [],
            }
            for r in rows[:15]
        ],
    }
