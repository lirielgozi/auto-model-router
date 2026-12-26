"""Shared parts: who is calling, answers, saved state and file paths."""
import hashlib
import json
import os
import re
import tempfile
import time

PLUGIN = "auto-model-router"
OWN_AGENTS = ("argus", "atlas")
KEEP_DAYS = 7
SCRATCH_NAMES = {"tmp", "temp", ".tmp", "scratch", "scratchpad"}
LONG_LOG = 200  # lines
LONG_LOG_BYTES = 100000  # a log can also be long with few lines


# --- Who is calling ---------------------------------------------------------

def is_main(payload):
    return not payload.get("agent_id") and not payload.get("agent_type")


def own_agent(payload):
    """The short name when the caller is an agent of this plugin, else None.

    Only the full name counts, so an agent of the user with the same short
    name is left alone.
    """
    plugin, _, name = str(payload.get("agent_type") or "").partition(":")
    return name if plugin == PLUGIN and name in OWN_AGENTS else None


# --- Answers ----------------------------------------------------------------

def deny(reason):
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}


def context(event, text):
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


# --- State, one small folder per session ------------------------------------

def state_root():
    base = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(tempfile.gettempdir(), PLUGIN)
    return os.path.join(base, "sessions")


def session_dir(payload):
    session = str(payload.get("session_id") or "")
    if not session:
        return None
    path = os.path.join(state_root(), hashlib.sha256(session.encode("utf-8")).hexdigest()[:24])
    os.makedirs(path, exist_ok=True)
    return path


def was_blocked(payload, kind):
    folder = session_dir(payload)
    return bool(folder) and os.path.exists(os.path.join(folder, "blocked-" + kind))


def mark_blocked(payload, kind):
    """Remember the block. False when that is not possible."""
    try:
        folder = session_dir(payload)
        if not folder:
            return False
        with open(os.path.join(folder, "blocked-" + kind), "w"):
            return True
    except OSError:
        return False


def load(payload, name):
    try:
        with open(os.path.join(session_dir(payload), name), encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except (OSError, TypeError, ValueError):
        return {}


def save(payload, name, data):
    folder = session_dir(payload)
    if not folder:
        return
    handle, part = tempfile.mkstemp(dir=folder)
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        json.dump(data, file)
    try:
        os.replace(part, os.path.join(folder, name))
    except OSError:  # Windows refuses while another hook reads the file
        os.unlink(part)


def clean_old_state():
    limit = time.time() - KEEP_DAYS * 86400
    try:
        folders = list(os.scandir(state_root()))
    except OSError:
        return
    for folder in folders:
        try:
            files = list(os.scandir(folder.path))
            if max([folder.stat().st_mtime] + [f.stat().st_mtime for f in files]) > limit:
                continue
            for file in files:
                os.unlink(file.path)
            os.rmdir(folder.path)
        except OSError:
            continue


# --- Paths ------------------------------------------------------------------

def normal(path, cwd=""):
    """One spelling for a path: forward slashes, no dots, C:/ for Git Bash's /c/."""
    path = str(path).replace("\\", "/")
    if path == "~" or path.startswith("~/"):
        path = os.path.expanduser("~").replace("\\", "/") + path[1:]
    if os.name == "nt":
        path = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:", path)
        if re.match(r"^[A-Za-z]:$", path):
            path += "/"
    if not re.match(r"^(/|[A-Za-z]:/)", path):
        if not cwd:
            return path
        path = normal(cwd) + "/" + path
    parts = []
    for part in path.split("/"):
        if part == ".." and parts and parts[-1] not in ("", "..") and not parts[-1].endswith(":"):
            parts.pop()
        elif part not in (".", "..") and (part or not parts):
            parts.append(part)
    joined = "/".join(parts)
    return joined + "/" if joined == "" or joined.endswith(":") else joined


def temp_roots(payload):
    roots = ["/tmp", "/var/tmp", "/private/tmp", "/var/folders", "/private/var/folders",
             tempfile.gettempdir(), payload.get("scratchpad_dir")]
    roots += [os.environ.get(name) for name in ("TMPDIR", "TEMP", "TMP")]
    return {normal(r).rstrip("/").lower() for r in roots if r and r.strip("/\\")}


def in_temp(path, payload, cwd=""):
    """Inside the system temp folder or the session's scratchpad."""
    full = normal(path, cwd).lower()
    return any(full.startswith(root + "/") for root in temp_roots(payload))


def is_scratch(path, payload, cwd=""):
    """As in_temp, and also any folder that is named like a scratch folder."""
    full = normal(path, cwd).lower()
    if in_temp(full, payload) or full.rstrip("/") in temp_roots(payload):
        return True
    return bool(SCRATCH_NAMES & set(full.split("/")))


def looks_like_log(path):
    path = str(path).replace("\\", "/").lower()
    folder, _, name = path.rpartition("/")
    if re.search(r"\.log(\.\d+)?(\.gz)?$", name) or re.search(r"[-_.]logs?\.(txt|out|json|jsonl)$", name):
        return True
    if name == "nohup.out" or "/var/log/" in path:
        return True
    in_logs = bool({"log", "logs"} & set(folder.split("/")))
    return in_logs and bool(re.search(r"\.(txt|out|err|jsonl)$", name))


def is_long(path):
    """True or False for a file that can be read, None when it cannot."""
    try:
        if not os.path.isfile(path):
            return None
        if os.path.getsize(path) > LONG_LOG_BYTES:
            return True
        with open(path, "rb") as file:
            return file.read().count(b"\n") > LONG_LOG
    except OSError:
        return None
