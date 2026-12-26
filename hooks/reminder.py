"""Suggests an agent after a run of reads or browser calls. It never blocks."""
import common

LOOKS = {"Read", "Grep", "Glob", "WebSearch", "WebFetch"}
BROWSERS = ("mcp__Claude_Browser__", "mcp__claude-in-chrome__")
ENOUGH = 3
STATE = "reminder.json"
TEXT = {
    "looks": "That was %d reads or searches in a row. If more are needed, hand them over and get only the "
             "answer back: auto-model-router:argus looks things up, auto-model-router:atlas reads and "
             "compares many files." % ENOUGH,
    "browser": "That was %d browser calls in this turn. auto-model-router:atlas can finish the page "
               "work and return only the result." % ENOUGH,
}


def check(payload):
    if not common.is_main(payload):
        return None
    tool = str(payload.get("tool_name") or "")
    kind = "looks" if tool in LOOKS else "browser" if tool.startswith(BROWSERS) else ""
    turn = str(payload.get("prompt_id") or "")
    state = common.load(payload, STATE)
    if state.get("turn") != turn:
        state = {"turn": turn}
    if kind != "looks":
        state["looks"] = 0  # Something else came between the reads
    due = False
    if kind:
        state[kind] = int(state.get(kind) or 0) + 1
        due = state[kind] >= ENOUGH and kind not in state.get("told", [])
        if due:
            state["told"] = state.get("told", []) + [kind]
    common.save(payload, STATE, state)
    return common.context("PostToolUse", TEXT[kind]) if due else None


def break_run(payload):
    """A shell command also ends a run of reads."""
    state = common.load(payload, STATE)
    if state.get("looks"):
        state["looks"] = 0
        common.save(payload, STATE, state)
