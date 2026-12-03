"""The customer conversation's state, enforced in code (ARCHITECTURE.md §6.1).

    UNVERIFIED --verify ok--> VERIFIED --handover--> HANDED_OVER
        | 3 failed attempts
        +------> LOCKED (15 min, then UNVERIFIED again)

Side-effect tools (reboot, technician booking) work in two steps: the first call creates a *pending
confirmation*; only a call with its id in a LATER user turn executes it. "The customer said yes" is then a fact
the code checked, not a claim of the model.
"""
import secrets as _secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from linecare import config
from linecare.language import NAMES as LANGUAGE_NAMES
from linecare.policy.escalation import REPEAT_WINDOW_DAYS
from mocks import clock

UNVERIFIED, VERIFIED, LOCKED, HANDED_OVER = "UNVERIFIED", "VERIFIED", "LOCKED", "HANDED_OVER"


@dataclass
class PendingAction:
    confirmation_id: str
    tool: str
    arguments: dict
    summary: str
    created_turn: int


@dataclass
class Session:
    conv_id: str
    state: str = UNVERIFIED
    account_no: str | None = None
    first_name: str | None = None
    language: str | None = None
    area_code: str | None = None
    plan_name: str | None = None
    router_model: str | None = None
    account_status: str | None = None
    message_language: str = "en"                     # language of the latest customer message
    channel: str = "chat"                            # of the latest message: chat or voice
    failed_attempts: int = 0
    locked_until: datetime | None = None
    turn: int = 0
    last_user_text: str = ""                          # this turn's message (redacted), for the confirmation gate
    model: str | None = None                          # the model answering this turn (the gate asks the same one)
    decisions: list = field(default_factory=list)     # confirmation-gate records of this conversation
    reboots: int = 0
    fixes: list = field(default_factory=list)        # fixing actions that succeeded: {"tool", "turn"}
    tool_log: list = field(default_factory=list)     # ok results as short lines: {"tool", "result", "turn"}
    diagnostics: dict = field(default_factory=dict)  # latest ok result per diagnostic tool (technician policy)
    kb_sources: list = field(default_factory=list)   # "PUB-02 §2. The 2.4 GHz and 5 GHz bands"
    open_case_ref: str | None = None
    case_category: str | None = None
    appointment: dict | None = None
    handover_id: str | None = None
    outcome: str | None = None                       # the customer's answer via record_outcome
    logged_outcome: str | None = None                # conversations.outcome in the database
    pending_crm_sync: bool = False                   # a case could not be written to the CRM
    repeat_contact: bool = False                     # the CRM shows earlier cases for the same issue (S9)
    repeat_categories: dict = field(default_factory=dict)  # case category -> recent cases (escalation policy)
    pending: dict = field(default_factory=dict)      # confirmation_id -> PendingAction
    secrets: set = field(default_factory=set)        # raw PINs / dates passed to verify_customer
    said_accounts: set | None = None                 # account numbers the customer gave (None: no customer turn,
                                                     # the tools are called by code, as in unit tests)
    read_back: dict | None = None                    # voice: account number heard, waiting for "yes"
    choice_unclear: bool = False                     # this turn: a bare yes to the agent's either/or question
    identity_phase_upto: int = 0                     # history index: user messages before it were sent unverified
    history: list = field(default_factory=list)

    # --- turns ---------------------------------------------------------------------------
    def begin_turn(self) -> None:
        """Called once per user message: counts the turn, ends an expired lock, drops stale confirmations."""
        self.turn += 1
        self.last_user_text = ""
        self.choice_unclear = False
        if self.state == LOCKED and self.locked_until and clock.now() >= self.locked_until:
            self.state, self.failed_attempts, self.locked_until = UNVERIFIED, 0, None
        self.pending = {cid: p for cid, p in self.pending.items()
                        if self.turn - p.created_turn <= config.CONFIRMATION_TTL_TURNS}

    @property
    def verified(self) -> bool:
        return self.state == VERIFIED

    # --- identity ------------------------------------------------------------------------
    def record_failed_attempt(self) -> bool:
        """Count a failed verification; returns True when this attempt locked the conversation."""
        self.failed_attempts += 1
        if self.failed_attempts >= config.MAX_IDENTITY_ATTEMPTS:
            self.state = LOCKED
            self.locked_until = clock.now() + timedelta(minutes=config.IDENTITY_LOCK_MINUTES)
            return True
        return False

    def lock(self) -> None:
        """Lock this conversation now (also when the account number was locked by other conversations)."""
        self.state = LOCKED
        self.locked_until = clock.now() + timedelta(minutes=config.IDENTITY_LOCK_MINUTES)

    def attempts_left(self) -> int:
        return max(config.MAX_IDENTITY_ATTEMPTS - self.failed_attempts, 0)

    def mark_verified(self, customer: dict) -> None:
        self.state = VERIFIED
        self.failed_attempts = 0
        self.account_no = customer["account_no"]
        self.first_name = customer["first_name"]
        self.language = customer["language"]
        self.area_code = customer["area_code"]
        self.plan_name = customer["plan_name"]
        self.router_model = customer["router_model"]
        self.account_status = customer["status"]

    def record_fix(self, tool: str) -> None:
        """A fixing action succeeded (restart, guided steps); record_outcome may be used from the next turn."""
        self.fixes.append({"tool": tool, "turn": self.turn})

    # --- confirmations -------------------------------------------------------------------
    def create_pending(self, tool: str, arguments: dict, summary: str) -> PendingAction:
        """A new offer replaces an earlier pending offer for the same tool."""
        self.pending = {cid: p for cid, p in self.pending.items() if p.tool != tool}
        action = PendingAction(f"CF-{_secrets.token_hex(3).upper()}", tool, arguments, summary, self.turn)
        self.pending[action.confirmation_id] = action
        return action

    def take_pending(self, tool: str, confirmation_id: str) -> tuple[PendingAction | None, str | None]:
        """Return (action, None) if it may run now, else (None, reason). A taken action cannot run twice."""
        action = self.pending.get(str(confirmation_id).strip().upper())
        if action is None:
            return None, "unknown_or_expired_confirmation"
        if action.tool != tool:                      # the offer stays open for its own tool
            return None, "confirmation_for_other_tool"
        if action.created_turn >= self.turn:
            return None, "confirm_in_next_turn"
        del self.pending[action.confirmation_id]
        return action, None

    # --- prompt --------------------------------------------------------------------------
    def state_block(self) -> str:
        """Facts for the system prompt. Never the PIN, date of birth, address, phone or email."""
        lines = [f"today: {clock.now():%A %Y-%m-%d %H:%M}",
                 f"the customer's latest message is in {LANGUAGE_NAMES[self.message_language]}: reply in "
                 f"{LANGUAGE_NAMES[self.message_language]}",
                 f"identity: {self.state.lower()}"]
        if self.channel == "voice":
            # Without the second half the voice evals (T18.C5) showed advice given in words without search_help and
            # a restart or a visit offered without its tool call: "short" was read as "do less".
            lines.append("channel: voice (the reply is spoken): at most two short sentences, no lists, no ids "
                         "read in full. Only the spoken reply is short, not the work: make every tool call the step "
                         "needs in this same turn (search_help before giving device steps; reboot_router, "
                         "change_wifi_channel or book_technician before offering them)")
            if self.read_back and not self.read_back.get("confirmed") and not self.verified:
                lines.append(f"account number heard: {self.read_back['account']}: read back the number and ask "
                             "whether it is right; call verify_customer with it again only after the customer "
                             "confirms (the PIN or date of birth they said is kept, do not ask for it again)")
        if self.verified:
            lines += [f"customer first name: {self.first_name}", f"account status: {self.account_status}",
                      f"plan: {self.plan_name}",
                      f"router: {self.router_model}", f"remote reboots used: {self.reboots} of "
                      f"{config.MAX_REBOOTS_PER_CONVERSATION}"]
        elif self.state == UNVERIFIED and self.failed_attempts:
            lines.append(f"verification attempts left: {self.attempts_left()}")
        elif self.state == LOCKED:
            lines.append(f"identity checks locked until {self.locked_until:%H:%M}")
        elif self.state == HANDED_OVER:
            lines.append(f"handed over to a colleague ({self.handover_id}): take no further actions")
        if self.repeat_categories and self.state != HANDED_OVER:
            history = ", ".join(f"{n} cases about {c}" for c, n in self.repeat_categories.items())
            lines.append(f"CRM history: {history} in the last {REPEAT_WINDOW_DAYS} days: the same problem again is a "
                         "repeat contact; "
                         "offer a colleague (handover_to_human, reason repeat_contact)")
        if self.kb_sources and self.state != HANDED_OVER:
            # Found by the simulated customers (T18.D2): a search about reactivation returned the bank-transfer
            # section, and the next question ("can I pay in cash?") got "no information" and a colleague instead.
            lines.append("help articles: you have only the passages your earlier searches returned; for a question "
                         "they do not answer, call search_help with it before saying you do not have the "
                         "information or offering a colleague")
        if self.open_case_ref:
            lines.append(f"open case: {self.open_case_ref} ({self.case_category})")
        if self.appointment:
            lines.append(f"technician booked: {self.appointment['label']}")
        for action in self.pending.values():
            lines.append(f"waiting for the customer's answer to: {action.summary} "
                         f"(confirmation_id {action.confirmation_id})")
        if self.choice_unclear:
            lines.append("the customer's latest message agrees but does not say which of the options in your previous "
                         "message they mean: do nothing yet; tell them the answer is unclear and ask which one")
        if any(f["turn"] < self.turn for f in self.fixes) and self.outcome is None and self.state != HANDED_OVER:
            # Found by the evals: after "it works now" Gemma asked "may I record this as resolved?" instead.
            lines.append("a fix was tried: when the customer says whether it works, call record_outcome at once "
                         "(do not ask permission to record it)")
        return "\n".join(f"- {line}" for line in lines)
