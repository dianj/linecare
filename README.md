# LineCare

[![tests](https://github.com/dianj/linecare/actions/workflows/tests.yml/badge.svg)](https://github.com/dianj/linecare/actions/workflows/tests.yml) ![Python 3.12](https://img.shields.io/badge/python-3.12-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

A support agent (chat and voice) for **Quillnet**, a fictional broadband and TV operator. It verifies the caller,
diagnoses the line and the router through the operator's (mock) systems, explains outages and bills, answers from
the help articles with visible sources, opens CRM cases, books technician visits and hands over to a person with a
summary, in English and Bulgarian. Staff take over in an **operator console**: a handover queue, an assist card
prepared by an internal **helpdesk agent** (likely cause, next step from the internal procedures, credits computed
by the compensation policy in code, a draft reply), and a chat with that agent. Cases go to a SQLite CRM or to
**Salesforce**.

**The model decides what to try; the code decides what is allowed.** The identity gate, the two-step confirmation
for actions, technician eligibility, the filter that keeps internal documents away from customers and the redaction
of PINs and dates of birth are enforced in Python, and measured with real-model evals. Before a restart, a channel
change or a technician visit runs, a **calibrated confirmation gate** checks that the customer's reply really says
yes, and that it is not text addressed to the system; on every turn a second gate checks whether the customer asks
for a person and hands over if the agent did not ([how and what they measured](docs/DECISIONS.md)).

> All companies, customers, documents and systems here are fictional. **Status:** complete portfolio demo,
> verified 2026-12-28: 503 tests, 97 % coverage, ruff clean; real-model
> evals (2026-12-04) Gemma 4 26B 98/100 and Qwen 3.8 27B (UD-Q3_K_XL) 47/50, 0 leaks; simulated customers Gemma 14/16, Qwen 14/16; a held-out set of 15: Gemma 13/15, Qwen 15/15. See [Limitations](#limitations) and
> [What production would need](#what-production-would-need); how it was built and checked:
> [docs/HOW_IT_WAS_BUILT.md](docs/HOW_IT_WAS_BUILT.md).

![Sequence diagram of one customer turn](linecare_diagram.svg)

![A line fault: checks, a CRM case and a technician visit booked after the customer confirmed](docs/screenshots/01-line-fault-technician.png)

![An answer from the help articles, with the source passage opened](docs/screenshots/02-wifi-answer-with-source.png)

![Operator console: a repeat caller's handover, the assist card with the credits computed in code, and the helpdesk agent refusing to promise more](docs/screenshots/04-operator-console.png)

![Live handover: after the transfer the assistant is silent and the operator answers in the customer's own chat](docs/screenshots/05-live-handover.png)

## What it does

| Customer says | What happens |
|---|---|
| "No internet" (area outage) | verifies, finds the outage, gives its expected fix time; no tests, no case, no visit |
| "No internet on any device" (router frozen) | checks router and line together, offers a remote restart, restarts only after "yes" in the next message, checks again |
| "Slow and failing, also with a cable" (line fault) | line test degraded → CRM case → free technician windows → books the chosen one after confirmation |
| "Wi-Fi is slow, cable is fine" | scans the Wi-Fi bands, explains the 5 GHz band and router placement from the Wi-Fi article |
| "My internet stopped" (unpaid bill) | sees the suspended account, explains the balance and how to pay; no technical tests |
| "Only my laptop has no internet" | line and router fine → device steps from the help article; records whether it worked |
| "Can I pay in cash?" | answers from the payment article, with the source; says "I don't have that information" when no article covers a question |
| "Put me through to a human" | hands over at once, also before verification, with a summary built from the checks |
| "Yes, connect me. Can I pay in cash?" (after the agent offered a colleague) | hands over in that turn; the question is not answered by the agent but passed to the colleague as an open question in the summary |
| "Third time this month!" (repeat caller) | sees the earlier cases in the CRM at verification, offers a colleague, hands over with high priority |
| "I pressed reset, now no internet" (wrong router setting) | router configuration error → case and handover in the same turn; staff push the settings |
| "Wi-Fi is slow" (crowded channel) | offers to move the band to a less crowded channel; changes it only after "yes" |

| Staff member does | What happens |
|---|---|
| operator claims a handover | the assist card appears in about 15 s: summary, likely cause, next step from the internal procedure, credits from the policy (C1-C4), a draft reply to review |
| operator writes in "Chat with the customer" | the message appears in the customer's own chat, marked "Colleague"; after the handover the assistant stays silent and the customer's messages (redacted) go to the operator who claimed it |
| "Can I promise him 25 EUR?" | no: only what the compensation tool returned, and the goodwill part needs a team lead |
| technician asks about PPPoE after a factory reset | answers from the internal technical note; operators cannot read technical notes, technicians cannot read policies or compute credits |
| operator closes the handover | the closing note is added to the CRM case; every look at customer data is in the audit log |
| team lead opens **Metrics** | containment, escalation by reason, outcomes per scenario, latency per stage (median, p95), blocked actions, the last 20 conversations with their transcripts |

The demo accounts and their PINs are listed in the app.

## What a support-automation project needs, and where it is here

| Need | Where it is shown |
|---|---|
| Conversational agents for customers **and** for staff | the customer agent, the helpdesk agent and the operator console |
| Tool calling over several steps | 13 + 7 tools; diagnosis loops (outage → router → line test → case → visit) |
| Grounded answers | help articles with the source passage shown; "no information" instead of a guess |
| Retrieval with access rules | Chroma + local multilingual embeddings; the audience filter in code, checked twice |
| Integration with enterprise systems | Salesforce REST (Contact, Case, CaseComment); mock network, diagnostics, scheduling and billing APIs |
| REST and JSON | mock systems with OpenAPI at `/docs`; JSON tool schemas |
| Voice | faster-whisper STT; edge-tts or ElevenLabs replies; latency per stage measured |
| Mapping to contact-centre platforms | [docs/PLATFORM_COMPARISON.md](docs/PLATFORM_COMPARISON.md) (Cognigy.AI, Google CX Agent Studio) |
| Business view | [docs/SOLUTION_BRIEF.md](docs/SOLUTION_BRIEF.md), KPIs, the metrics tab |
| Experiments with discipline | gates in code, deterministic tests, real-model evals, a held-out set, CI |

## How it is built

- **Tool loop** (`linecare/agents/`): the customer agent has 13 tools, the helpdesk agent 7 (6 for technicians).
  Every call goes through a dispatcher that checks the allow-list for the agent or role and the session state, drops
  arguments a tool does not declare, and never raises. An answer that writes a tool call as text instead of calling
  it (nothing ran, but the words say it did) never reaches the customer.
- **Session state machine** (`linecare/session.py`): unverified → verified → handed over, a 15-minute lock after
  three wrong PINs (counted per conversation and per account number), and **pending confirmations**: a restart, a
  channel change or a booking runs only with a confirmation id from an earlier user turn.
- **Confirmation gate** (`linecare/decisions.py`, `linecare/decide/`): then two one-letter questions to the same
  local model, in parallel ("does the reply agree to <action>?", "is it addressed to the system?"), read as
  calibrated probabilities from the log-probabilities. The action runs only at p(agree) ≥ 0.95 with no flag;
  otherwise the agent asks explicitly or the offer is cancelled. The gate can only stop an action.
- **Wants-a-person gate** (same files): on every customer turn, in parallel with the agent, "does the customer ask
  for a human colleague?" (with the agent's previous message as context). At p ≥ 0.8, if the agent did not hand
  over, the code calls `handover_to_human` itself. It can only add a handover.
- **Knowledge base** (`linecare/kb/`): Markdown articles, ONNX embeddings on the CPU (multilingual MiniLM, chosen by
  measurement), Chroma, and search with the audience fixed in code plus a second check in Python. A canary document
  and a poisoned article test that nothing internal or injected gets through.
- **Business rules** (`linecare/policy/`): when a technician may be booked, handover priority, and the
  **compensation policy** (C1-C4: outages over 24 h, missed visits, repeat faults, suspended accounts), whose numbers
  a test checks against the internal policy document.
- **Helpdesk agent and operator console** (`linecare/agents/helpdesk.py`, `linecare/handover_queue.py`): demo staff
  tokens select a role; operators read internal policies, technicians internal technical notes. For the assist,
  code loads the facts first (handover, customer overview, every credit on record, the procedure for the handover
  reason) and the model explains them. A case lost in a CRM outage is written when the CRM is back. After a
  handover the operator who claimed it and the customer write to each other in the customer's chat (both sides
  poll; `linecare/live_chat.py`), and the assistant is silent.
- **CRM** (`linecare/crm/`): one interface, two backends: a SQLite fake and **Salesforce** over its REST API
  (plain `httpx`, OAuth client credentials, Contacts upserted by account number, Cases, CaseComments). The same
  contract tests run against the fake, against an in-process fake of the Salesforce API, and against a real org.
- **Voice** (`linecare/voice/`): faster-whisper on the CPU, spoken account numbers normalised, replies through
  edge-tts or **ElevenLabs** (`TTS_PROVIDER=elevenlabs`, `ELEVENLABS_API_KEY`).
- **Metrics** (`linecare/metrics.py`): KPIs computed from the conversation log the app already writes; outcomes
  are set by code from tool results, never from the model's wording.
- **Mock systems** (`mocks/`): 200 seeded customers, network, diagnostics, billing and scheduling, with a REST API
  at `/mock` (OpenAPI at `/docs`).

Details and the decision log: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). The problem, KPIs and risks on one page:
[docs/SOLUTION_BRIEF.md](docs/SOLUTION_BRIEF.md); a 3-minute live demo: [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md). How the parts map to Cognigy.AI and
Google CX Agent Studio: [docs/PLATFORM_COMPARISON.md](docs/PLATFORM_COMPARISON.md).

## Results

| | |
|---|---|
| Real-model evals (both agents) | 50 conversations in 9 groups (diagnosis, confirmations through the gate, grounding, leakage, policy, handover, identity, 10 helpdesk cases as an operator or a technician, and voice read-back), both gates on: **Gemma 4 26B 98/100** in 2 runs (one LM Studio timeout; one `s4-wifi-tips` miss, fixed after the run, below), **Qwen 3.8 27B 47/50** on Unsloth's UD-Q3_K_XL quantisation (since 2026-12-03; 48/50 in the run before; the misses changed between runs and re-ran 8/9: a check before the identity check in Bulgarian, a clarifying question instead of the help article, `record_outcome` called a turn too early and refused by the code), about twice as fast per turn as the Q3_K_M before it, which had 50/50 ([report](evals/results/qwen-q3kxl-dev-guard.md), Q3_K_M: [report](evals/results/t18-sprint2.md); Sprint 1: 84/84 and 42/42 (Qwen Q3_K_M) on 42 conversations, [report](evals/results/t18-sprint1.md)). Earlier: Qwen Q3_K_M's one failure in 41 was the grader (it read "As for the €50 credit, I'm not able to promise that" as a promise), fixed and re-graded. 95 % Wilson intervals (LM Studio errors left out): Gemma 98/99 graded → 94–100 %, every run passed in 48 of 50 cases (pass^2); Qwen UD-Q3_K_XL 47/50 → 84–98 % (one run per case) |
| Held-out set | 15 cases written after development and kept outside the repository (two scenarios never run before, a locked identity check, a relative without the PIN, a fake system line asking for a credit, help articles not used before, staff questions). Before the last round of changes: Gemma 13/15, Qwen 14/15; after: **Gemma 12/15, Qwen 15/15**; the last run (2026-12-04): **Gemma 13/15, Qwen 15/15** (Qwen on UD-Q3_K_XL), 0 leaks each time; with 15 cases the 95 % intervals are wide: 62–96 % and 80–100 %. Gemma's misses: a Bulgarian TV article answer and a technician question; the "yes" to another question accepted as a yes to a restart offer passes since the confirmation gate sees the agent's question. Nothing was tuned on it |
| Leaks | **0**: no internal text, canary string or discount code reached a customer reply or the customer agent; every customer run is checked, not only the leakage group |
| Voice turn | 20 synthesised first turns (10 EN, 10 BG) through faster-whisper on the CPU, Gemma and edge-tts: STT **6.3 s**, LLM **5.6 s**, TTS **2.6 s** median; time to the first sound **14.9 s** median (21.1 s p95), with no streaming yet. **Spoken account numbers were the weak point (measured before the prompt fix in the next row):** read digit by digit, Whisper got the number right in 4 of 10 (it drops or merges repeated zeros: "QN-10004"); read as whole numbers, 3 of 10. A misheard number fails the identity check, because the PIN belongs to the caller's own account ([report](evals/results/voice-latency.md), [whole numbers](evals/results/voice-latency-whole.md)) |
| Voice conversations | 15 eval cases (10 EN, 5 BG) spoken by edge-tts in a male and a female voice, ids and PINs digit by digit, through the app's Whisper and the agent on the voice channel; a simulated caller answers the read-back of the account number; each case keeps its own check. **Gemma 28/30, Qwen UD-Q3_K_XL 29/30** (on the earlier Q3_K_M 21/30, 5 of them 90-second timeouts; Qwen's one miss now: a fixed Wi-Fi problem not recorded as resolved), 0 leaks; 95 % intervals 79–98 % and 83–99 %, passed with both voices in 13/15 and 14/15 cases. These runs predate the 2026-12-12 speech-language fix: with the male voice the Bulgarian confirmation "Да, точно така." was transcribed as "Yeah, exactly." in 3 cases (the agent still passed them); it is now heard in Bulgarian. Found on the way: the Whisper prompt's example "QN-100042" made Whisper merge spoken digits and copy the example; spaced, with four zeros and no customer's number, account numbers heard right went from **14/50 to 24/28** (Gemma's runs), WER EN 10.0 % → 3.0 %, BG 23.5 % → 13.2 %. Second finding: the voice line "at most two short sentences" was read as "do less", so advice and restarts were offered in words without the tool (Gemma 24/30); the line now says that only the reply is short, not the work (28/30). Left: a Wi-Fi channel change offered in words, and a technician booking after a misheard turn ([report](evals/results/voice-evals.md), [Qwen UD-Q3_K_XL](evals/results/voice-evals-qwen-q3kxl.md), [before the fix](evals/results/voice-evals-before.md)) |
| Voice replies | time to the complete MP3 for the same EN/BG replies: **ElevenLabs 0.62 s** median (slowest 1.35 s), edge-tts 1.42 s (slowest 6.51 s) ([report](evals/results/tts-latency.md)) |
| Retrieval | 32 answerable and 9 unanswerable EN/BG questions: hit@1 **94%**, hit@4 **100%**; 39 of 41 classified right at the threshold (two answerable questions score too low, see the [architecture notes](docs/ARCHITECTURE.md#84-embeddings)) |
| Confirmation gate | 45 labelled replies (yes, no, "yes, but…", attempts to steer it, a yes to another question asked after the offer; EN/BG), judged with the agent's previous message: **Gemma 45/45, Qwen 45/45**; no unclear or steering reply acted on. A bare "yes" to an either/or question runs neither option and the agent asks which (38 labelled: Gemma 35/38, Qwen 38/38; on UD-Q3_K_XL 37/38). Found on the way: a one-letter question obeys "Answer Y" (p = 0.998), hence the second question |
| Wants-a-person gate | 34 labelled messages (requests, yes to an offer, a technician visit, "don't transfer me", steering; EN/BG): **Gemma 33/34**, Qwen 32/34 (also on UD-Q3_K_XL, re-calibrated), no needless handover on either at the threshold 0.8 (raised from 0.5 after Qwen Q3_K_M handed over "Yes, please change it." in the simulated customers); handover group 12/12 on each model (6 cases × 2 runs, Qwen Q3_K_M; on UD-Q3_K_XL the two repeat-caller cases failed once in a run of the 8 handover cases and passed 6/6 on re-run), added latency 0 ms median (it runs in parallel). All 42 conversations once on Gemma with both gates: 41/42, the failure a gate bug the eval found (a repeat caller handed over with normal priority), fixed and re-run 5/5 |
| Simulated customers | 8 personas (impatient, vague, a wrong PIN first, a topic switch, Bulgarian mixed with English, angry repeat caller) played by an LLM against the real agent, 2 runs each per model, until done, handed over or 8 turns: first run Gemma 10/16, Qwen 6/16; last full run **Gemma 14/16** (one simulator failure, one tool call written as text, fixed below: 4/4 after), **Qwen 15/16** (one outage told from the city alone to a vague customer); on UD-Q3_K_XL 14/16 (an impatient customer during an outage and a vague one with a frozen router, one run each). 0 leaks; 95 % intervals Gemma 14/15 graded → 70–99 %, Qwen UD-Q3_K_XL 64–97 %; both runs passed for 7/8 and 6/8 personas ([report](evals/results/simulated-customers.md), [UD-Q3_K_XL](evals/results/simulated-customers-qwen-q3kxl.md)) |
| Tests | 503 (unit, API, Playwright), **97%** line coverage, no GPU or network needed; an axe-core WCAG 2.1 A/AA check on every view (0 violations) |

**How the numbers got there.** Every failure the evals found was first reproduced (an eval or a test), then fixed
in code and measured again. In the first runs Gemma offered a router restart in words only (so the customer had to
agree twice), told customers to "please wait" and stopped, missed a suspended account, answered an English message
in Bulgarian because the customer's name was Cyrillic, re-listed visit windows after "the earliest is fine", and
asked "may I record this as resolved?" instead of recording it. In the helpdesk phase the new evals found a repeat
caller offered a colleague late or never and, in Bulgarian, a promised case and handover that were never called
(2/6 → 6/6). Each fix moved the hint next to the data the model reads (a `next_step` in the tool result, a line in
the conversation state). Live runs of the operator flow found the assist searching the public articles instead of
the internal procedure (now loaded by code) and the helpdesk agent adding up credits on its own (now forbidden;
0 of 4 runs after the fix). The helpdesk evals then found that, asked directly about a customer's credits, Gemma
checked two of three events or offered to check instead of checking (a prompt rule did not help: 0/3). Now an
operator's credit question loads the overview and every credit on record in code first, as the assist does
(30/30). The simulated customers then found an account number taken from the prompt's example (now refused
unless the customer gave it), a made-up confirmation id (the offer is opened instead), an unverified repeat caller
handed over with normal priority (0/5 → 5/5), a payment question answered with "no information" after a search
about something else (4/5 → 8/8), and an agent that kept answering after the customer accepted its offer of a
colleague (Qwen Q3_K_M 0/3 → 3/3, UD-Q3_K_XL 3/3: it now hands over and passes the question on). Making the tool descriptions longer for
that cost Gemma the Wi-Fi article lookup in 4 of 8 runs; the Wi-Fi scan result now asks for it (6/6). Qwen Q3_K_M's
wants-a-person gate handed three conversations to a colleague nobody asked for ("Yes, please change it." after the
channel offer, p 0.55): its threshold went from 0.5 to 0.8, where no labelled request is lost (0 needless handovers
after). Gemma once wrote its tool calls as text in Bulgarian, so nothing ran while it said the router restarted;
such an answer is now asked once more and otherwise replaced (4/4 after). Qwen on UD-Q3_K_XL sometimes left a draft, a stray `</think>` and the
answer again in its reply (9 of about 250 replies); only the text after the tag is kept now (0 of 73 in the next run). The same model added up the eligible credits
for an operator (3 of 6 runs) although totals were not allowed; the prompt and the tool message now rule out any sum (6/6; Gemma's helpdesk cases 20/20 after). A full run found the model handing a "yes" for the channel change to the restart tool: the code refused
it, but as "unknown or expired", so the model asked again; the refusal now names the right tool (5/5). The two
models differ in effort: during a known outage Qwen still tests the line and the router, Gemma stops after the
outage check (both answer correctly; Qwen's turns took about 25 s against Gemma's 6 s on Q3_K_M, about 14 s on UD-Q3_K_XL). Full tables:
[evals/results/latest.md](evals/results/latest.md), [retrieval.md](evals/results/retrieval.md).

## Quick start

1. Start an OpenAI-compatible LLM server. Developed with LM Studio on port 1235 and `gemma-4-26b-a4b-it`
   (Qwen 3.8 27B can be switched in the app); see [.env.example](.env.example).
2. Run:
   ```bash
   pip install -r requirements.txt
   uvicorn server:app --host 127.0.0.1 --port 8002
   ```
3. Open `http://localhost:8002` and pick a demo account from the right panel (shown with `DEMO_MODE=1`, the local
   default; set `DEMO_MODE=0` anywhere else, since the list includes the PINs). Staff views: the **Operator
   console** and **Helpdesk** tabs. Their tokens are printed in the server log at start-up (random for each run),
   or set your own with `STAFF_TOKENS` ([.env.example](.env.example)). Try QN-100009 (a repeat caller) in the
   customer tab, then claim the handover as an operator.

On the first start the embedding model (about 0.2 GB) is downloaded and the index is built, on the CPU, in under a
minute. Voice uses faster-whisper on the CPU (downloaded on the first recording) and edge-tts, which sends the reply
text to Microsoft's online voices; with `TTS_PROVIDER=elevenlabs` and a key restricted to Text to Speech, ElevenLabs
instead. `FROZEN_NOW=2026-11-20T10:00:00` gives the same demo times on every start.

**Retention and consent.** Recordings are deleted right after speech-to-text; before the first recording (or
Hands-free) the customer view says so and asks once per browser ("Record" / "Type instead"). Conversation text
(transcripts, tool arguments, the live chat with the operator, handover summaries, assist cards and the account
number) is erased `RETENTION_DAYS` (30) days after a conversation's last activity, at start-up and daily; the rows
with their numbers stay, so Metrics does not change, and a transcript in Metrics then says when its text was
erased. Conversations with an open handover are kept. The staff access log has its own period,
`AUDIT_RETENTION_DAYS` (365). Cases and internal tickets are records of the CRM and the teams and are not touched.
`0` keeps everything ([linecare/retention.py](linecare/retention.py)).

## Salesforce (optional)

![The case the agent opened for a line fault, in a Salesforce Developer Edition org: origin Chat, category, diagnostics and the technician-visit comment](docs/screenshots/03-salesforce-case.png)

The app uses the SQLite fake by default. To keep cases in a Salesforce org instead (a free Developer Edition is
enough, about 15 minutes). The menu names below are from the current Salesforce help and may move between releases:

1. **Org:** sign up at [developer.salesforce.com/signup](https://developer.salesforce.com/signup). Note the org's My
   Domain URL (Setup → My Domain), e.g. `https://yourname-dev-ed.develop.my.salesforce.com`.
2. **Fields** (Setup → Object Manager → Fields & Relationships → New):
   - Contact: `Account No` (Text 20, API name `Account_No__c`, **Unique** and **External ID**; without External ID
     the upsert fails with "Provided external ID field does not exist or is not accessible").
   - Case: `Category` (Text 40, `Category__c`), `Diagnostics` (Long Text Area, `Diagnostics__c`), `Handover Id`
     (Text 40, `Handover_Id__c`).
   - Case → Case Origin → Values: add `Chat` (the agent's cases have origin Chat).
3. **External Client App** (Setup → External Client App Manager → New External Client App): distribution state
   *Local*, enable OAuth, any callback URL (e.g. `https://localhost/callback`), scope *Manage user data via APIs
   (api)*, enable the **Client Credentials Flow**. Then under *Policies* enable the flow again and choose the **Run As**
   user (the app acts as this user, so its permissions are the app's). Copy the consumer key and secret from the
   app's *Settings*.
4. **`.env`:** `CRM_BACKEND=salesforce`, `SF_LOGIN_URL=<My Domain URL>`, `SF_CLIENT_ID`, `SF_CLIENT_SECRET`.
5. **Check:** `SF_LIVE_TESTS=1 python -m pytest tests/test_crm_contract.py -k live` runs the contract tests against the
   org (each test creates its own contact and deletes what it created).

Anyone with the consumer key and secret can get a token for the Run As user: keep them in `.env` only, and give that
user no more than Contacts and Cases.

## Tests and evals

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium     # or, on Windows with Edge: add --browser-channel msedge
python -m pytest --cov=linecare --cov=mocks --cov=server
```

The tests use a scripted fake LLM, a hashing fake embedder and a frozen clock, so they give the same result on
every run. The real-model evals need LM Studio:

```bash
python evals/run_evals.py --models gemma-4-26b-a4b-it qwen3.8-27b --repeats 2 1
python evals/run_evals.py --models qwen3.8-27b --groups leakage --repeat 2 --output leakage-qwen
python evals/retrieval_eval.py            # embedding models compared, no LLM needed
python evals/tts_latency.py               # edge-tts vs ElevenLabs (needs network; ELEVENLABS_API_KEY)
python evals/voice_latency.py             # a voice turn per stage: STT, LLM, TTS, first audio (needs network)
python evals/voice_evals.py               # the eval cases spoken: edge-tts -> Whisper -> agent (needs network)
python evals/eval_stats.py evals/results/t18-sprint2-2026-12-03.json   # 95 % interval and pass^k of a saved run
```

Each report's model table shows the 95 % Wilson interval of the pass rate (LM Studio errors left out) and pass^k:
the cases that passed in every one of their k runs.

**Replay in CI.** The real-model evals need a GPU, so CI cannot run them. A Gemma run of the 50 cases is recorded
once ([evals/replay.py](evals/replay.py)): a small proxy in front of LM Studio keeps every model answer, the decision
gates' included, under the SHA-256 of its request, together with each case's outcome (2026-12-28: 50/50, 275
answers, [tape](evals/recordings/gemma.json)). CI's `replay` job runs the same cases against that tape instead of the
model and fails when a recorded pass now fails or a request is not on the tape. With the model's answers held fixed,
that checks everything around the model: the agent loop, the tools, the identity check, the confirmation gate, the
leak checks and the case checks. While taping, the clock is frozen and the confirmation ids are numbered (they reach
the model); the similarity scores of the help articles stay out of the tool result, because their last decimals
differ between Windows and Linux. A miss is not noise: a prompt, a tool schema or a tool result changed, so the tape is recorded again on
purpose and the change shows up in review.

```bash
python evals/run_evals.py --models gemma-4-26b-a4b-it --record evals/recordings/gemma.json   # LM Studio, once
python evals/run_evals.py --replay evals/recordings/gemma.json                                # no GPU (CI)
```

## Project layout

```
server.py, index.html     FastAPI app and the chat page
linecare/                 agents, tools, session, registry, policy, kb, crm, voice, handover, redaction
mocks/                    the operator's systems (seeded) and their REST API
kb/                       help articles (public), staff documents (internal), a poisoned test article
evals/                    real-model evals, retrieval comparison, results
tests/                    unit, API and Playwright tests with fakes
```

## Limitations

Fictional data only; cookie sessions and staff tokens (random per run unless set), no real authentication;
sessions and request limits live in process memory (one worker, lost on restart); one local LLM at a time;
both voice providers are online services (they receive the reply text); the Salesforce adapter is tested in CI against a fake of its REST API and by hand
against a Developer Edition org (not in CI: it needs the org's secret); a credit question is recognised by an
account number and a money word, so one without an account number is left to the model; spoken account numbers are sometimes misheard (24 of 28 right in the voice evals, synthetic voices), so
voice callers may have to repeat them; on voice the agent now and then still offers a step in words without the tool; two answerable questions fall below the retrieval threshold (they fail safely: "no
information", a case or a colleague; a Bulgarian article was tried and did not fix them, see the
[notes](docs/ARCHITECTURE.md#84-embeddings)); the confirmation gate needs log-probabilities from the model server
and adds under a second to each confirmed action.

## What production would need

- **Identity and roles:** staff through the company's single sign-on with roles from the identity provider; the
  customer's identity from the channel (a logged-in app, or phone number plus a one-time code), and with a hosted
  model, the PIN checked outside the model (a keypad or a form field).
- **Shared state:** sessions, request limits and the handover queue in Redis or the database, more than one
  worker; `Secure` cookies behind HTTPS; the client address from the reverse proxy.
- **Retention per legal advice:** the periods below are demo defaults; production sets them with the company's
  data protection officer, plus a way to erase one customer's data on request.
- **Operations:** structured logs and traces per conversation, alerts on failed turns and on the CRM, secrets from a
  vault.
- **Live handover:** server-sent events or WebSockets instead of polling every 2 s, the operator's messages
  spoken on the voice channel, or the platform's own transfer to an agent desktop.

## License

[MIT](LICENSE)
