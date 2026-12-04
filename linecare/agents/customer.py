"""The customer agent: one user turn through the shared loop, with the session gate and secrets redaction."""
import concurrent.futures
import json
import time
from dataclasses import dataclass, field

from linecare import config, db, decisions
from linecare.agents.loop import THINK_TAG, looks_like_a_tool_call, run_tool_loop, trim_history
from linecare.agents.prompts import build_customer_prompt
from linecare.handover import ACTION_TOOLS, DIAGNOSTIC_TOOLS, describe
from linecare.language import detect_language
from linecare.redaction import redact_arguments, redact_history, redact_text
from linecare.registry import execute_tool_call
from linecare.session import HANDED_OVER
from linecare.tool_schemas import CUSTOMER_TOOLS
from linecare.voice.sentences import SentenceStream, split_sentences
from linecare.voice.speech_text import accounts_in
from mocks.scenarios import DEMO_BY_ACCOUNT

CAP_REACHED_REPLY = ("Sorry, I could not finish that. Please tell me again what you need, or I can connect you "
                     "with a colleague.")
HANDOVER_REPLY = {
    "en": "I'm connecting you with a colleague now. You are number {position} in the queue. They will see a summary "
          "of this conversation, so you won't have to repeat anything.",
    "bg": "Свързвам ви с колега. Вие сте номер {position} на опашката. Колегата ще види резюме на разговора, така че "
          "няма да се налага да повтаряте.",
}
OPEN_QUESTIONS_REPLY = {
    "en": "I have passed your question on to them as well.",
    "bg": "Предадох на колегата и въпроса ви.",
}
# The answer still had a tool call written as text after one more try: it may say an action ran that did not.
TOOL_TEXT_REPLY = {
    "en": "Sorry, something went wrong on my side and nothing was done yet. Could you tell me again what you need?",
    "bg": "Извинете, при мен възникна грешка и все още нищо не е направено. Можете ли да ми кажете отново какво "
          "ви трябва?",
}
_gate_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="wants-human")


@dataclass
class TurnResult:
    reply: str
    tool_calls: list = field(default_factory=list)  # [{name, arguments (redacted), status, result}]
    rounds: int = 0
    llm_ms: int = 0
    tools_ms: int = 0
    cap_reached: bool = False
    gate_wait_ms: int = 0      # time the turn waited for the "wants a person" gate after the agent's answer


class _Speaker:
    """Streamed turns: the model's text, cut into sentences, out to `on_sentence` as soon as each is complete.

    The "wants a person" gate decides before the first sentence leaves: when it will hand over, the agent's own
    answer is held back and the handover reply is said instead. The confirmation gate needs nothing here: it runs
    inside the tool calls, which finish before the final answer starts."""

    def __init__(self, on_sentence, hold_back):
        self.on_sentence, self.hold_back = on_sentence, hold_back
        self.stream, self.checked, self.muted, self.said = SentenceStream(), False, False, []
        self.draft_ended = False   # a leaked "</think>": what follows repeats the draft already spoken (loop.py)

    def text(self, piece: str) -> None:
        for sentence in self.stream.feed(piece):
            self._say(sentence)

    def _say(self, sentence: str) -> None:
        if self.draft_ended:
            return
        if "think>" in sentence:
            head, closing, tail = sentence.partition("</think>")
            head = THINK_TAG.sub("", head).strip()
            if closing and (head or self.said):
                self.draft_ended = True     # the customer hears the draft to its end; it is not said twice
                sentence = head
            else:                           # nothing said yet: the answer starts after the tag
                sentence = THINK_TAG.sub("", tail if closing else sentence).strip()
            if not sentence:
                return
        if not self.checked:
            self.checked = True
            self.muted = self.hold_back()
        if looks_like_a_tool_call(sentence):
            self.muted = True        # a tool call written as text: the turn's reply is replaced (TOOL_TEXT_REPLY)
        if not self.muted:
            self.said.append(sentence)
            self.on_sentence(sentence)

    def finish(self, reply: str, replaced: bool) -> None:
        """The end of the turn: the rest of the answer, or the reply that replaced it (handover, tool cap)."""
        rest = self.stream.flush()
        if not replaced:
            if rest:
                self._say(rest)
            return
        for sentence in split_sentences(reply):
            self.said.append(sentence)
            self.on_sentence(sentence)


def _remember(session, name: str, result: dict) -> None:
    """Keep successful checks and actions for the technician policy and the handover summary."""
    if result.get("status") != "ok" or name not in DIAGNOSTIC_TOOLS + ACTION_TOOLS + ("search_help",):
        return
    if name in DIAGNOSTIC_TOOLS:
        session.diagnostics[name] = result
    try:
        line = describe(name, result)
    except (KeyError, TypeError):
        line = "ok"
    session.tool_log.append({"tool": name, "result": line, "turn": session.turn})


def _summary(result: dict) -> str:
    """A short, secret-free line for the audit log."""
    keys = ("verified", "verdict", "outage_in_area", "account_status", "accepted", "reason", "confirmation_id",
            "answerable", "case_ref", "appointment_id", "handover_id", "outcome")
    return ", ".join(f"{k}={result[k]}" for k in keys if k in result) or result.get("status", "")


def run_customer_turn(session, text: str, model: str, *, channel: str = "chat", stt_ms: int = None,
                      on_sentence=None, on_filler=None) -> TurnResult:
    """Run one customer message. On success the session's history is replaced by the redacted new history.

    With `on_sentence` the answer is streamed: each sentence goes there as soon as the model has written it (see
    _Speaker). With `on_filler` too, it is called once when the model's first round asks for tools before anything
    was said, so the caller can play a short phrase while the tools and the next rounds run (linecare/voice/filler.py).
    If the model call fails, the exception propagates and the session history is left as it was.
    """
    session.begin_turn()
    session.said_accounts = (session.said_accounts or set()) | accounts_in(text)
    session.message_language = detect_language(text)
    session.model = model
    session.last_user_text = redact_text(text, session.secrets, identity_phase=not session.verified)
    if channel == "voice" and session.channel != "voice":
        db.update_conversation(session.conv_id, channel="voice")
    session.channel = channel
    was_verified = session.verified
    wants_human = _start_wants_human_gate(session, model)
    _check_choice(session, model)
    history = list(session.history) + [{"role": "user", "content": text}]
    calls: list = []
    tools_ms = 0
    filler_asked = False

    def execute(name: str, raw_arguments: str) -> str:
        nonlocal tools_ms, filler_asked
        if on_filler and speaker and not filler_asked and not speaker.said:
            filler_asked = True      # the first tool call of the turn, and the customer has heard nothing yet
            on_filler()
        started = time.perf_counter()
        result = execute_tool_call("customer", session, name, raw_arguments)
        _remember(session, name, result)
        tools_ms += int((time.perf_counter() - started) * 1000)
        try:
            arguments = json.loads(raw_arguments or "{}")
        except json.JSONDecodeError:
            arguments = {}
        arguments = redact_arguments(name, arguments) if isinstance(arguments, dict) else {}
        calls.append({"name": name, "arguments": arguments, "status": result.get("status"), "result": result,
                      "summary": _summary(result)})
        return json.dumps(result, ensure_ascii=False)

    def after_round():
        # Everything the caller said before verification counts as identity-phase text from now on.
        if session.verified and session.identity_phase_upto < len(history):
            session.identity_phase_upto = len(history)
        if session.secrets or session.verified:
            redact_history(history, session.secrets, session.identity_phase_upto)

    speaker = None
    if on_sentence:
        speaker = _Speaker(on_sentence, hold_back=lambda: _requested_handover_reply(session, calls) is not None or (
            wants_human is not None and session.state != HANDED_OVER and decisions.wants_human(wants_human.result())))
    turn_start = len(history)
    msg, rounds, llm_ms = run_tool_loop(
        model=model, system_prompt=lambda: build_customer_prompt(session.state_block()), tools=CUSTOMER_TOOLS,
        history=history, execute=execute, after_round=after_round, on_text=speaker.text if speaker else None)

    cap_reached = bool(msg.tool_calls)
    reply = CAP_REACHED_REPLY if cap_reached else (msg.content or "").strip()
    text_tool_call = not cap_reached and looks_like_a_tool_call(reply)
    if text_tool_call:
        reply = TOOL_TEXT_REPLY[session.message_language if session.message_language in TOOL_TEXT_REPLY else "en"]
    last_message = reply     # the model already has its earlier text in the tool-call messages of this turn
    if speaker and not cap_reached and not text_tool_call:
        # Text the model wrote before a tool call was spoken, so it is part of the reply the customer sees.
        said_before = [m["content"].strip() for m in history[turn_start:]
                       if m["role"] == "assistant" and m.get("tool_calls") and (m.get("content") or "").strip()]
        reply = "\n\n".join(said_before + ([reply] if reply else []))
    started = time.perf_counter()
    handover_reply = _finish_wants_human_gate(session, wants_human, execute, calls) or _requested_handover_reply(
        session, calls)
    gate_wait_ms = int((time.perf_counter() - started) * 1000) if wants_human else 0
    if handover_reply:
        reply = last_message = handover_reply
    if speaker:
        speaker.finish(reply, replaced=bool(handover_reply) or cap_reached or text_tool_call or speaker.muted)
    history.append({"role": "assistant", "content": last_message})
    redact_history(history, session.secrets, session.identity_phase_upto)

    trimmed = trim_history(history)
    session.identity_phase_upto = max(session.identity_phase_upto - (len(history) - len(trimmed)), 0)
    session.history = trimmed

    user_text = redact_text(text, session.secrets, identity_phase=not was_verified)
    db.log_turn(session.conv_id, "user", user_text, model, stt_ms=stt_ms)
    db.log_turn(session.conv_id, "assistant", redact_text(reply, session.secrets), model, llm_ms=llm_ms,
                tools_ms=tools_ms, rounds=rounds, tool_calls=calls)
    if session.verified and not was_verified:
        demo = DEMO_BY_ACCOUNT.get(session.account_no)    # metrics: resolution by scenario (demo customers only)
        db.update_conversation(session.conv_id, account_no=session.account_no, language=session.language,
                               scenario_tag=demo.scenario if demo else None)
    return TurnResult(reply=reply, tool_calls=calls, rounds=rounds, llm_ms=llm_ms, tools_ms=tools_ms,
                      cap_reached=cap_reached, gate_wait_ms=gate_wait_ms)


def _start_wants_human_gate(session, model: str):
    """Ask "does the customer ask for a person?" in a worker thread, while the agent answers. None when off or moot."""
    if not config.DECISION_GATE or session.state == HANDED_OVER:
        return None
    context = {"previous": decisions.previous_agent_message(session.history)}
    return _gate_pool.submit(decisions.decider(model).ask_sync, decisions.WANTS_HUMAN, session.last_user_text,
                             context)


def _check_choice(session, model: str) -> None:
    """T18.A9: when the agent's previous message has an "or", ask whether the customer only agreed without saying
    which option. Before the agent's call (it has to know), so only these turns wait for it."""
    if not config.DECISION_GATE or session.state == HANDED_OVER:
        return
    previous = decisions.previous_agent_message(session.history)
    if not decisions.offers_a_choice(previous):
        return
    decision = decisions.decider(model).ask_sync(decisions.CHOICE_UNCLEAR, session.last_user_text,
                                                 {"previous": previous})
    session.choice_unclear = decisions.choice_unclear(decision)
    session.decisions.append({**decision.record.model_dump(mode="json"), "tool": None,
                              "policy_action": "ask_which" if session.choice_unclear else "none"})


def _requested_handover_reply(session, calls) -> str | None:
    """After a handover the customer asked for (a person, or a yes to the agent's offer of one), the agent leaves
    the conversation: its own text is replaced by the fixed reply, so it cannot go on answering questions that are
    now the colleague's (they are in the summary's open_questions). Other reasons keep the agent's explanation."""
    done = [c for c in calls if c["name"] == "handover_to_human" and c["status"] == "ok" and not c.get("by")]
    if not done or (done[-1]["arguments"] or {}).get("reason") != "customer_request":
        return None
    language = session.message_language if session.message_language in HANDOVER_REPLY else "en"
    reply = HANDOVER_REPLY[language].format(position=done[-1]["result"]["queue_position"])
    if (done[-1]["arguments"] or {}).get("open_questions"):
        reply += " " + OPEN_QUESTIONS_REPLY[language]
    return reply


def _finish_wants_human_gate(session, future, execute, calls) -> str | None:
    """If the customer asked for a person and the agent did not hand over, hand over in code. Returns the reply
    that replaces the agent's (the agent may have answered as if it could go on), or None."""
    if future is None:
        return None
    decision = future.result()
    # A bare "yes" to "..., or shall I connect you with a colleague?" does not ask for a person either (T18.A9).
    handover = decisions.wants_human(decision) and session.state != HANDED_OVER and not session.choice_unclear
    session.decisions.append({**decision.record.model_dump(mode="json"), "tool": "handover_to_human",
                              "policy_action": "handover" if handover else "none"})
    if not handover:
        return None
    # A repeat caller keeps the high priority the agent would have given (reason repeat_contact).
    reason = "repeat_contact" if session.repeat_contact or session.repeat_categories else "customer_request"
    execute("handover_to_human", json.dumps({
        "reason": reason, "customer_view": "The customer asked to talk to a person.",
        "suggested_next_step": "Continue from the summary; the assistant did not hand over by itself."}))
    calls[-1]["by"] = "wants_human_gate"
    result = calls[-1]["result"]
    if result.get("status") != "ok":
        return None
    language = session.message_language if session.message_language in HANDOVER_REPLY else "en"
    return HANDOVER_REPLY[language].format(position=result["queue_position"])
