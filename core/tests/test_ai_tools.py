"""The tool round trip in the AI client (#5469, slice 2): tools offered with the model free to
choose, no extra call when none is used, every call answered in ONE message with the model's reply
unchanged, a failed call still gets a result, at most two rounds, the last with tools allowed no
more, and the same tool list on every request. A scripted stand-in for the service; no network."""

from __future__ import annotations

import asyncio
import json
import unittest
from typing import Any

from dmbot.ai import (
    AIError,
    AIModels,
    AIModelTier,
    AnthropicClient,
    Tool,
    ToolCall,
    ToolResult,
)

TOOLS = (
    Tool("calendar", "The calendar.", {"type": "object", "properties": {}, "required": []}),
    Tool(
        "when",
        "When a moment is.",
        {
            "type": "object",
            "properties": {"what": {"type": "string"}},
            "required": ["what"],
        },
    ),
)


def text(words: str) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": words}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 10, "output_tokens": 3},
    }


def uses(*calls: tuple[str, str, dict[str, Any]]) -> dict[str, Any]:
    return {
        "content": [
            {"type": "text", "text": "Let me look."},
            *({"type": "tool_use", "id": i, "name": n, "input": a} for i, n, a in calls),
        ],
        "stop_reason": "tool_use",
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }


class Response:
    def __init__(self, body: Any) -> None:
        self.status = 200
        self._body = body

    async def __aenter__(self) -> Response:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    async def json(self) -> Any:
        return self._body

    async def text(self) -> str:
        return json.dumps(self._body)


class Session:
    """Answers each request with the next scripted body and keeps what was sent."""

    closed = False

    def __init__(self, *bodies: dict[str, Any]) -> None:
        self.bodies = list(bodies)
        self.sent: list[dict[str, Any]] = []

    def post(self, url: str, *, json: Any, headers: Any) -> Response:
        self.sent.append(json)
        return Response(self.bodies.pop(0))


def client(*bodies: dict[str, Any]) -> tuple[AnthropicClient, Session]:
    session = Session(*bodies)
    return AnthropicClient("sk-secret", AIModels.same("m"), session=session), session  # type: ignore[arg-type]


class Runner:
    def __init__(self, fail: bool = False, slow: bool = False, slow_only: str = "") -> None:
        self.calls: list[ToolCall] = []
        self.fail, self.slow, self.slow_only = fail, slow, slow_only
        self.cancelled = False

    async def __call__(self, call: ToolCall) -> ToolResult:
        self.calls.append(call)
        try:
            if self.slow or call.name == self.slow_only:
                await asyncio.sleep(5)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        if self.fail:
            raise RuntimeError("secret detail")
        return ToolResult(f"result of {call.name}")


class TheRoundTrip(unittest.IsolatedAsyncioTestCase):
    async def ask(self, ai: AnthropicClient, run: Runner, **kw: Any) -> Any:
        return await ai.complete_with_tools(
            "system", "question", tier=AIModelTier.FAST, tools=TOOLS, run=run, **kw
        )

    async def test_no_tool_call_is_one_request_and_the_answer(self) -> None:
        ai, session = client(text("Yes."))
        run = Runner()
        got = await self.ask(ai, run)
        self.assertEqual((got.reply.text, got.rounds, got.trace), ("Yes.", 0, ()))
        self.assertEqual(len(session.sent), 1)
        self.assertEqual(run.calls, [])
        body = session.sent[0]
        self.assertEqual(body["tool_choice"], {"type": "auto"})
        self.assertEqual([t["name"] for t in body["tools"]], ["calendar", "when"])
        self.assertTrue(all(t["strict"] for t in body["tools"]))
        self.assertTrue(
            all(t["input_schema"]["additionalProperties"] is False for t in body["tools"])
        )

    async def test_calls_are_run_and_all_results_go_back_in_one_message(self) -> None:
        first = uses(("a", "calendar", {}), ("b", "when", {"what": "Midsummer"}))
        ai, session = client(first, text("It is in 12 days."))
        run = Runner()
        got = await self.ask(ai, run)
        self.assertEqual(got.reply.text, "It is in 12 days.")
        self.assertEqual((got.rounds, [t.call.id for t in got.trace]), (1, ["a", "b"]))
        self.assertEqual([c.name for c in run.calls], ["calendar", "when"])
        second = session.sent[1]
        roles = [m["role"] for m in second["messages"]]
        self.assertEqual(roles, ["user", "assistant", "user"])
        self.assertEqual(second["messages"][1]["content"], first["content"])  # (unchanged)
        results = second["messages"][2]["content"]
        self.assertEqual([r["tool_use_id"] for r in results], ["a", "b"])
        self.assertTrue(all(r["type"] == "tool_result" for r in results))
        self.assertEqual(second["tools"], session.sent[0]["tools"])  # (same bytes every call)
        self.assertEqual(second["tool_choice"], {"type": "auto"})

    async def test_a_failing_tool_still_gets_a_result_marked_as_an_error(self) -> None:
        ai, session = client(uses(("a", "calendar", {})), text("I can't say."))
        got = await self.ask(ai, Runner(fail=True))
        (result,) = session.sent[1]["messages"][2]["content"]
        self.assertTrue(result["is_error"])
        self.assertNotIn("secret detail", json.dumps(session.sent[1]))
        self.assertTrue(got.trace[0].result.error)

    async def test_an_unoffered_tool_is_never_run(self) -> None:
        ai, session = client(uses(("a", "delete_everything", {})), text("No."))
        run = Runner()
        await self.ask(ai, run)
        self.assertEqual(run.calls, [])
        self.assertTrue(session.sent[1]["messages"][2]["content"][0]["is_error"])

    async def test_tools_that_take_too_long_give_error_results(self) -> None:
        ai, session = client(uses(("a", "calendar", {})), text("Not sure."))
        got = await self.ask(ai, Runner(slow=True), tools_timeout_s=0.05)
        self.assertTrue(got.trace[0].result.error)
        self.assertTrue(session.sent[1]["messages"][2]["content"][0]["is_error"])

    async def test_at_most_two_rounds_and_the_last_allows_no_more_tools(self) -> None:
        ai, session = client(
            uses(("a", "calendar", {})),
            uses(("b", "calendar", {})),
            text("Done."),
        )
        got = await self.ask(ai, Runner())
        self.assertEqual((got.reply.text, got.rounds), ("Done.", 2))
        choices = [b["tool_choice"]["type"] for b in session.sent]
        self.assertEqual(choices, ["auto", "auto", "none"])
        self.assertEqual(session.sent[2]["tools"], session.sent[0]["tools"])

    async def test_a_model_that_still_asks_after_the_last_round_is_an_error(self) -> None:
        ai, _ = client(
            uses(("a", "calendar", {})), uses(("b", "calendar", {})), uses(("c", "calendar", {}))
        )
        with self.assertRaises(AIError):
            await self.ask(ai, Runner())

    async def test_an_input_that_does_not_fit_the_schema_is_never_run(self) -> None:
        for bad in ({}, {"what": 5}, {"what": "x", "extra": 1}):
            ai, session = client(uses(("a", "when", bad)), text("No."))
            run = Runner()
            await self.ask(ai, run)
            self.assertEqual(run.calls, [], bad)
            self.assertTrue(session.sent[1]["messages"][2]["content"][0]["is_error"])

    async def test_a_cut_or_refused_reply_with_a_call_is_never_run(self) -> None:
        for stop in ("max_tokens", "refusal"):
            body = uses(("a", "calendar", {}))
            body["stop_reason"] = stop
            ai, session = client(body)
            run = Runner()
            with self.assertRaises(AIError):
                await self.ask(ai, run)
            self.assertEqual((run.calls, len(session.sent)), ([], 1))

    def test_the_schema_check(self) -> None:
        moment = Tool(
            "between",
            "d",
            {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["today", "date"]},
                    "plus": {"type": "integer"},
                },
            },
        )
        self.assertTrue(moment.accepts({"kind": "today", "plus": 0}))
        self.assertFalse(moment.accepts({"kind": "event", "plus": 0}))  # (not a listed value)
        self.assertFalse(moment.accepts({"kind": "today", "plus": True}))  # (a bool is no number)
        self.assertFalse(moment.accepts({"kind": "today"}))  # (strict: every field)
        self.assertFalse(moment.accepts("today"))

    async def test_only_the_slow_tool_fails_and_it_is_cancelled(self) -> None:
        ai, session = client(
            uses(("a", "calendar", {}), ("b", "when", {"what": "x"})), text("Partly.")
        )
        run = Runner(slow_only="when")
        got = await self.ask(ai, run, tools_timeout_s=0.05)
        flags = [r.get("is_error", False) for r in session.sent[1]["messages"][2]["content"]]
        self.assertEqual(flags, [False, True])  # (in order; the finished one keeps its result)
        self.assertEqual([t.result.error for t in got.trace], [False, True])
        self.assertTrue(run.cancelled)

    async def test_a_tool_failure_never_reaches_the_log(self) -> None:
        ai, _ = client(uses(("a", "calendar", {})), text("No."))
        with self.assertLogs("dmbot.ai", level="DEBUG") as logs:
            await self.ask(ai, Runner(fail=True))
        self.assertNotIn("secret detail", "\n".join(logs.output))

    async def test_a_call_that_cannot_be_read_makes_the_reply_unusable(self) -> None:
        body = uses(("a", "calendar", {}))
        body["content"].append({"type": "tool_use", "id": 5, "name": "when", "input": {}})
        ai, session = client(body)
        with self.assertRaises(AIError):
            await self.ask(ai, Runner())
        self.assertEqual(len(session.sent), 1)
        empty = text("")
        empty["stop_reason"] = "tool_use"
        ai, _ = client(empty)
        with self.assertRaises(AIError):
            await self.ask(ai, Runner())

    async def test_the_tier_client_passes_everything_on(self) -> None:
        from dmbot.ai import TierClient

        ai, session = client(uses(("a", "calendar", {})), text("Done."))
        tier = TierClient(ai, AIModelTier.FAST, "sidebar", cache_system=True)
        got = await tier.complete_with_tools("system", "q", tools=TOOLS, run=Runner())
        self.assertEqual((got.reply.text, got.rounds), ("Done.", 1))
        self.assertEqual(session.sent[0]["system"][0]["cache_control"], {"type": "ephemeral"})

    async def test_an_ordinary_call_sends_no_tools(self) -> None:
        ai, session = client(text("Hi."))
        await ai.complete("system", "question", tier=AIModelTier.FAST)
        self.assertNotIn("tools", session.sent[0])
        self.assertNotIn("tool_choice", session.sent[0])
        self.assertEqual(len(session.sent[0]["messages"]), 1)


class TheGeminiTier(unittest.IsolatedAsyncioTestCase):
    async def test_a_tool_conversation_never_goes_to_gemini(self) -> None:
        from dmbot.ai import GeminiClient
        from tests.test_ai_gemini import MODELS
        from tests.test_ai_gemini import Session as GeminiSession

        gem = GeminiSession()  # (no answer: any request to it fails the test)
        claude = Session(text("Fine."))
        ai = AnthropicClient(
            "a-secret-key",
            MODELS,
            session=claude,  # type: ignore[arg-type]
            gemini=GeminiClient("g", session=gem),  # type: ignore[arg-type]
        )
        got = await ai.complete_with_tools(
            "system", "q", tier=AIModelTier.CREATIVE, tools=TOOLS, run=Runner()
        )
        self.assertEqual(got.reply.text, "Fine.")
        self.assertEqual(gem.sent, [])
        self.assertEqual(len(claude.sent), 1)
        self.assertIn("tools", claude.sent[0])
