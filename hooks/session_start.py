"""Gives Claude the short rules when a session starts."""
import common

RULES = """The auto-model-router plugin has two agents, argus and atlas. Every token in the main conversation is sent again with each later step, so \
keep it small: the main conversation plans, decides and talks to the user, and agents do the long work.

If it only checks, send it to argus. If it changes or does something, send it to atlas.
- auto-model-router:argus: lookups, searches, status, a verdict from a log, waiting with a time cap, a build, test or install command given word for word.
- auto-model-router:atlas: code changes, fix rounds, reading many files, research, work in a browser, and decided commands such as commit, push, pull request and merge.

How:
- Real work is delegated with a full brief: goal, files, exact commands, what done looks like. A one-step answer or a tiny edit stays here.
- A new job gets a new agent. An agent is resumed only to correct its own work, and only while it is small (under about 200k tokens).
- Reports stay under 1,500 characters. Details go to a file, and only the needed part is read.
- The strongest model is chosen for an agent only with a stated reason.
- Whoever makes pictures checks them. The main conversation looks only at pictures it shows the user.
- If a hook blocks a command, its message names the agent to use."""


def check(payload):
    common.clean_old_state()
    if payload.get("agent_id") or common.own_agent(payload):
        return None
    return common.context("SessionStart", RULES)
