"""Blocks reading a whole long log into the main conversation."""
import common


def check(payload):
    if not common.is_main(payload) or payload.get("tool_name") != "Read":
        return None
    call = payload.get("tool_input") or {}
    path = call.get("file_path")
    if not isinstance(path, str) or not common.looks_like_log(path):
        return None
    limit = call.get("limit")
    if isinstance(limit, (int, float)) and 0 < limit <= common.LONG_LOG:
        return None
    cwd = str(payload.get("cwd") or "")
    if common.is_scratch(path, payload, cwd) or not common.is_long(common.normal(path, cwd)):
        return None
    return common.deny(
        "This is a long log. Read a part of it with offset and a limit of up to %d lines, search it with "
        "Grep, or ask auto-model-router:argus for the lines you need." % common.LONG_LOG)
