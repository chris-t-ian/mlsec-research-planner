# Prompt for a new chat: rethink the UI of the MLsec Research Planner

Paste everything below the line into a new chat. Attach, if the chat can read files: the
project overview doc, `docs/handoff.md`, the Experiment Card mockup
(https://claude.ai/artifact/HGD5EPwtWobcfgD9CwfHd9) and 2-3 screenshots of the current app
(Gate 1, a long literature phase, the Experiment Card).

---

I want to rethink the UI of my course project, the MLsec Research Planner, from scratch. Help me
decide on a new UI concept and turn it into a buildable spec. Do not write code yet.

## What the app does
A LangGraph agent for ML security research ideas: Planner -> Gate 1 (human approves, refines or
stops the plan) -> up to 3 parallel literature workers per round (local KB, arXiv, OpenAlex; up to
3 rounds) -> novelty judge (verdict "already done" / "partially done" / "no prior work found among
N papers judged", always with verbatim quotes; never "novel") -> targeted search in the closest
papers + second judge pass -> after "already done", Gate 1 again (design anyway / refine / stop) ->
experiment designer -> critic (deterministic checks + LLM overclaim check) -> Gate 2 with the
Experiment Card (approve / send back to designer with feedback / stop) -> Markdown report.
Experiments are planned, not executed. A run takes a few minutes and costs about $0.02. A demo
mode replays recorded runs offline.

## Current UI (Chainlit 2.12, chat layout) and what the click-through showed
- Everything is one chat stream: plan, ~100 progress steps (3 rounds x 3 workers + merges +
  judge steps), gate messages with buttons, the card (markdown + Plotly pipeline diagram +
  tables: Design, Parameters, Evidence for the verdict, Critic checks), the report.
- Problems found: gate messages and progress were in different parts of the page (the second
  Gate 1 appeared far above the progress, so the app looked hung); the long step list makes
  the page feel finished at the top while work continues below; no clear "what is it doing
  now"; the old project name "ML Privacy & Security Research Assistant" is still in the header;
  reopened chats are read-only. A short-term fix (time order, collapsed phases, live status
  line) is in progress and is not the redesign. One can see too much info about the pipeline process. For debugging and while developing that is good but things like showing "Gate 1 · pivot 0 · pivots left 2" or the title "mia-tvae-adult-cpu-k10" do not really help the user. Also the parameters selected are not really transparent to the user.
- Idea from me: a sidebar on the right (e.g. live progress or the current plan / verdict /
  card next to the conversation).

## Hard constraints
- Deadline: graded live walkthrough on Dec 23, 2026; target done Dec 20; Dec 21-22 rehearsal
  only. Today is Dec 16. Implementation by Claude Code subagents, about 1.5 days available for
  UI work, tested offline. Propose what fits, and a cut line.
- Stay on Chainlit 2.12 if the new ida can be built with it. Available: messages with actions, steps (collapsible), `cl.TaskList`,
  `cl.ElementSidebar` (right panel), `cl.CustomElement` (JSX components), Plotly elements,
  custom CSS/JS, chat settings, chat history sidebar on the left.
- Architecture: the core never imports Chainlit; it reports progress only through typed events
  (EventSink). The UI layer (`app/`) renders events and gate requests; it holds no logic. Gate
  payloads and the card come from typed contract objects; the card is rendered deterministically
  (no LLM in rendering, diagrams only from typed config values).
- Security: all model/paper text is untrusted; it is escaped so that no link becomes clickable
  (Chainlit autolinks are defeated in code); no raw HTML; user-facing errors never show
  tracebacks, keys or prompts. Any new rendering path must keep that.
- HITL gates stay (Gate 1, Gate 2), with the same actions. Verdict wording rules stay.
- Must work on a 2017 Intel MacBook in a normal browser, offline in demo mode.

## What I want from this chat
1. Two or three UI concepts (e.g. chat + right sidebar for live progress, chat + sidebar for
   the current artefact (plan -> verdict -> card), a stepper/timeline layout), each with a
   rough ASCII or simple mockup, what moves where, and how a 3-minute run and the two gates
   feel to a viewer in a live walkthrough.
2. For each: what it costs in Chainlit terms (which primitives, any custom element), risks,
   and what can be cut.
3. Your recommendation for this deadline.
4. Then, for the chosen concept, a spec I can hand to Claude Code: goal, screens/states (idle,
   running each phase, Gate 1, Gate 1 after a verdict, Gate 2 card, revision, run end, failure,
   demo mode, reopened chat), which event drives which UI change, acceptance criteria, test
   ideas, and a do-not-touch list (core, contracts, prompts, config).
Ask me questions where my preference decides the outcome; keep everything else to your
recommendation.
