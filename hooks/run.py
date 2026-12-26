"""Starts one hook: run.py session-start | command | read | reminder.

Reads the hook payload from stdin and prints at most one JSON answer. Any error
means no answer, so a broken hook never stops the work. The first lines also
run on Python 2, which then gives up so that the next Python is tried.
"""
import sys

if sys.version_info < (3, 9):
    sys.exit(1)

import json  # noqa: E402
import os  # noqa: E402

SETTING = {
    "session-start": "session_rules",
    "read": "read_guard",
    "reminder": "reminders",
}


# The last three are strict mode, which people turn on themselves. The same
# defaults are in plugin.json, for the settings screen.
DEFAULTS = {
    "session_rules": True,
    "agent_safety": True,
    "command_guard": False,
    "read_guard": False,
    "reminders": False,
}


def is_on(name):
    """The plugin option decides, then the default. AUTO_MODEL_ROUTER_OFF turns hooks off for one session."""
    off = os.environ.get("AUTO_MODEL_ROUTER_OFF", "").replace(",", " ").lower().split()
    if "all" in off or name in off:
        return False
    value = os.environ.get("CLAUDE_PLUGIN_OPTION_" + name.upper(), "").strip().lower()
    if DEFAULTS[name]:
        return value not in ("false", "0", "no", "off")
    return value in ("true", "1", "yes", "on")


def answer(event, payload):
    if not isinstance(payload, dict):
        return None
    if event == "command":
        import command_guard
        import safety_guard
        import common
        if common.own_agent(payload):
            return safety_guard.check(payload) if is_on("agent_safety") else None
        if common.is_main(payload) and is_on("reminders"):
            import reminder
            reminder.break_run(payload)
        return command_guard.check(payload) if is_on("command_guard") else None
    if event not in SETTING or not is_on(SETTING[event]):
        return None
    if event == "session-start":
        import session_start
        return session_start.check(payload)
    if event == "read":
        import read_guard
        return read_guard.check(payload)
    import reminder
    return reminder.check(payload)


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        result = answer(sys.argv[1], payload)
        if result:
            sys.stdout.write(json.dumps(result))
            sys.stdout.flush()
    except BaseException:  # A hook of this plugin always fails open
        pass


if __name__ == "__main__":
    main()
