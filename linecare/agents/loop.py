"""The shared tool-calling loop: model -> tool calls -> results -> model, until it answers or hits the cap."""
import re
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace

from openai import APIConnectionError, APITimeoutError, InternalServerError, OpenAI, RateLimitError

from linecare import config

# One retry at most (the SDK default is two, each with the full timeout): a stalled model must not hold a turn for
# minutes. The per-turn budget below caps all rounds together.
llm_client = OpenAI(base_url=config.LLM_BASE_URL, api_key="lm-studio", timeout=config.LLM_TIMEOUT_SECONDS,
                    max_retries=1)


# A tool call written into the answer text instead of the tool interface (seen on Gemma through LM Studio:
# '<call>reboot_router{confirmation_id="confirm_123"}</call>' and its <|"|> string quotes). Nothing ran, and the
# words around it say it did.
_TEXT_TOOL_CALL = re.compile(r"</?call>|</?tool_call>|<\|\"\|>|<\|tool_call")
TEXT_TOOL_CALL_NOTE = ("(Note from the system, not from the customer: your last answer wrote a tool call as text, so "
                       "nothing ran. Call tools only through the tool interface, and never say an action is done "
                       "before its tool result says so. Answer the customer's last message again.)")


def looks_like_a_tool_call(text: str) -> bool:
    return bool(text) and bool(_TEXT_TOOL_CALL.search(text))


# Qwen 3.8 27B UD-Q3_K_XL sometimes writes a draft and a second "</think>" although the prompt already closed the think
# block (reasoning off); LM Studio leaves both in the content. Only the text after the last closing tag is the answer.
THINK_TAG = re.compile(r"</?think>")


def strip_reasoning(text: str) -> str:
    if not text or "think>" not in text:
        return text
    before, closing, after = text.rpartition("</think>")
    if closing and not after.strip():
        return strip_reasoning(before)   # a tag at the very end: the answer is before it
    return THINK_TAG.sub("", after).strip()


class TurnTimeout(Exception):
    """The turn used up TURN_BUDGET_SECONDS; the caller answers with its "technical problem" reply."""


def assistant_message_to_dict(msg) -> dict:
    """An SDK message as a plain dict that can be re-sent."""
    entry = {"role": "assistant", "content": msg.content or ""}
    if msg.tool_calls:
        entry["tool_calls"] = [
            {"id": tc.id, "type": "function",
             "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}}
            for tc in msg.tool_calls
        ]
    return entry


RETRYABLE = (APIConnectionError, InternalServerError, RateLimitError)   # APITimeoutError is an APIConnectionError


def _complete(deadline: float, **request):
    """One completion within the turn's budget: each attempt gets at most the time left, and one retry (the client's
    max_retries) only while time is left. A timeout at the end of the budget is a TurnTimeout."""
    for attempt in range(llm_client.max_retries + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TurnTimeout(f"no answer within {config.TURN_BUDGET_SECONDS:.0f} s")
        try:
            return llm_client.with_options(timeout=min(config.LLM_TIMEOUT_SECONDS, remaining),
                                           max_retries=0).chat.completions.create(**request)
        except RETRYABLE as exc:
            out_of_time = time.monotonic() >= deadline - 0.05
            if out_of_time and isinstance(exc, APITimeoutError):
                raise TurnTimeout(f"no answer within {config.TURN_BUDGET_SECONDS:.0f} s") from exc
            if out_of_time or attempt == llm_client.max_retries:
                raise


def _streamed(deadline: float, on_text: Callable[[str], None], **request):
    """Like _complete, but the answer arrives as server-sent events: each text piece goes to `on_text` at once, the
    tool calls are put together from their pieces. A retry only before any text went out (it cannot be taken back);
    a stream still running at the end of the budget is closed and the turn is a TurnTimeout."""
    for attempt in range(llm_client.max_retries + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TurnTimeout(f"no answer within {config.TURN_BUDGET_SECONDS:.0f} s")
        sent_text = False
        try:
            stream = llm_client.with_options(timeout=min(config.LLM_TIMEOUT_SECONDS, remaining),
                                             max_retries=0).chat.completions.create(stream=True, **request)
            # A model that stalls in the middle of the answer: close the stream when the budget runs out.
            watchdog = threading.Timer(remaining, stream.close)
            watchdog.daemon = True
            watchdog.start()
            try:
                content, calls = [], {}
                for chunk in stream:
                    if time.monotonic() >= deadline:
                        raise TurnTimeout(f"no answer within {config.TURN_BUDGET_SECONDS:.0f} s")
                    if not chunk.choices:
                        continue
                    delta = chunk.choices[0].delta
                    if delta.content:
                        content.append(delta.content)
                        sent_text = True
                        on_text(delta.content)
                    for piece in delta.tool_calls or []:
                        call = calls.setdefault(piece.index, {"id": None, "name": "", "arguments": ""})
                        call["id"] = piece.id or call["id"]
                        if piece.function:
                            call["name"] += piece.function.name or ""
                            call["arguments"] += piece.function.arguments or ""
            finally:
                watchdog.cancel()
                stream.close()
        except TurnTimeout:
            raise
        except Exception as exc:
            if time.monotonic() >= deadline - 0.05:
                raise TurnTimeout(f"no answer within {config.TURN_BUDGET_SECONDS:.0f} s") from exc
            if sent_text or not isinstance(exc, RETRYABLE) or attempt == llm_client.max_retries:
                raise
            continue
        tool_calls = [SimpleNamespace(id=c["id"] or f"call_{i}", type="function",
                                      function=SimpleNamespace(name=c["name"], arguments=c["arguments"]))
                      for i, c in sorted(calls.items())]
        return SimpleNamespace(content="".join(content), tool_calls=tool_calls or None)


def run_tool_loop(*, model: str, system_prompt: Callable[[], str], tools: list, history: list,
                  execute: Callable[[str, str], str], after_round: Callable[[], None] = None,
                  max_rounds: int = None, on_text: Callable[[str], None] = None) -> tuple:
    """Run one user turn. Mutates `history`. Returns (final message, rounds, llm_ms).

    `system_prompt` is called on every round, so state changes from tools (e.g. a verified identity) reach the
    model at once. `after_round` runs after each round of tool calls (used for redaction). With `on_text` the model's
    answers are streamed and every text piece goes there as it arrives (text before a tool call too, followed by a
    blank line); the tools still run only after their round is complete.
    """
    max_rounds = config.MAX_TOOL_ROUNDS if max_rounds is None else max_rounds
    extra = {"reasoning_effort": config.LLM_REASONING_EFFORT} if config.LLM_REASONING_EFFORT else {}
    msg, rounds, llm_ms = None, 0, 0
    deadline = time.monotonic() + config.TURN_BUDGET_SECONDS
    note = []          # the one-time note after a tool call written as text; never kept in the history
    for _ in range(max_rounds + 1):
        started = time.perf_counter()
        request = dict(model=model, tools=tools, temperature=0.2, **extra,
                       messages=[{"role": "system", "content": system_prompt()}] + history + note)
        if on_text:
            msg = _streamed(deadline, on_text, **request)
        else:
            msg = _complete(deadline, **request).choices[0].message
        llm_ms += int((time.perf_counter() - started) * 1000)
        msg.content = strip_reasoning(msg.content)
        if not msg.tool_calls:
            # Asked once more, without streaming only: streamed text has already gone out. The caller replaces an
            # answer that still has the markup.
            if not on_text and not note and looks_like_a_tool_call(msg.content):
                note = [{"role": "user", "content": TEXT_TOOL_CALL_NOTE}]
                continue
            break
        note = []
        if on_text and (msg.content or "").strip():
            on_text("\n\n")      # text before a tool call ("Let me check.") is a sentence of its own
        rounds += 1
        history.append(assistant_message_to_dict(msg))
        for tc in msg.tool_calls:
            history.append({"role": "tool", "tool_call_id": tc.id,
                            "content": execute(tc.function.name, tc.function.arguments or "{}")})
        if after_round:
            after_round()
    return msg, rounds, llm_ms


def trim_history(history: list, max_turns: int = config.MAX_HISTORY_TURNS) -> list:
    """Keep the last `max_turns` user turns; cut only before a user message so tool-call pairs stay complete."""
    user_indexes = [i for i, m in enumerate(history) if m.get("role") == "user"]
    if len(user_indexes) <= max_turns:
        return history
    return history[user_indexes[-max_turns]:]
