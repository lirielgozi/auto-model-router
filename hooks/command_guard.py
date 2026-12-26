"""Keeps long shell work out of the main conversation.

Five kinds of command are blocked there: waiting in a loop, reading a log with
no line cap, a build, test or install run, git commit, push and pull request
work, and a search through a large folder tree. INLINE=1 lets a command through
after the same session was blocked for the same kind.
"""
import os
import re
import time

import common
import shell_words

POLL, LOG, BUILD, GIT, SWEEP = "polling", "log", "build", "git", "sweep"
LARGE_TREE = 2000  # files and folders
WALK_SECONDS = 1.0

MESSAGES = {
    POLL: "This waits for something in a loop. Hand the exact command and a time cap to "
          "auto-model-router:argus.",
    LOG: "This reads a log with no line cap. Add a cap (tail -n 50, -Tail 50, --tail 50) or ask "
         "auto-model-router:argus for the lines you need.",
    BUILD: "This is a build, test or install run. Hand the exact command to "
           "auto-model-router:argus and ask for pass or fail and the failing lines.",
    GIT: "This commits, pushes, or opens or merges a pull request. Hand it to auto-model-router:atlas "
         "with the branch, files, message and title already decided.",
    SWEEP: "This searches a large folder tree. Narrow it, cap the output, or hand it to "
           "auto-model-router:argus.",
}
INLINE_NOTE = "If it must run here, send it again with # INLINE=1 at the end."

SCRIPT_WORD = re.compile(
    r"^(build|test|tests|lint|typecheck|type-check|check|e2e|ci|compile|bundle|coverage|install)([:\-_.].*)?$")
INFO_FLAGS = {"--version", "--help", "-h", "--dry-run", "-version", "--collect-only", "--list-tests"}
TEST_TOOLS = {"pytest", "jest", "vitest", "mocha", "tsc", "tox", "nox", "ctest", "phpunit", "rspec",
              "msbuild", "ninja", "xcodebuild", "cypress", "playwright"}
READERS = {"cat", "less", "more", "bat", "nl", "tac", "zcat", "gc", "get-content", "type"}
LIMITERS = {"head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "findstr", "select-string", "sls",
            "measure-object", "measure", "sed", "awk", "jq", "sha256sum", "md5sum", "out-null"}


def inline_marker(script):
    """INLINE=1 as a prefix, or as a comment at the very end."""
    text = script.strip()
    return bool(re.match(r"INLINE=1\s", text)
                or re.match(r"\$env:INLINE\s*=\s*['\"]?1['\"]?\s*;", text, re.I)
                or re.search(r"(^|\s)#\s*INLINE=1$", text))


# --- Small helpers -----------------------------------------------------------

def plain(args):
    """Arguments that are not options."""
    return [a for a in args if not a.startswith("-")]


def has(args, *options):
    lows = [a.lower() for a in args]
    return any(low == o or low.startswith(o + "=") for low in lows for o in options)


def short_flag(args, letter):
    return any(re.fullmatch(r"-[A-Za-z]*" + letter + r"[A-Za-z]*\d*", a) for a in args)


def to_file(command):
    """Output goes to a file or nowhere, so it does not fill the conversation."""
    last = command.piped_to[-1] if command.piped_to else command
    return any(op in (">", ">>", ">|", "&>", "&>>") for op, _ in last.redirects)


def limited(command):
    """A later command in the pipeline cuts the output down."""
    for later in command.piped_to:
        if later.name in LIMITERS:
            return True
        if later.name in ("select-object", "select") and has(later.args, "-first", "-last", "-f", "-l"):
            return True
    return to_file(command)


def git_words(args):
    """The git arguments after global options such as -C and -c."""
    rest = list(args)
    folder = ""
    while rest and rest[0].startswith("-"):
        option = rest.pop(0)
        if option in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") and rest:
            value = rest.pop(0)
            folder = value if option == "-C" else folder
    return folder, rest


# --- One check for each kind -------------------------------------------------

def is_wait(command):
    name, args = command.name, command.args
    sub = [a.lower() for a in plain(args)[:2]]
    if name == "watch" and args:
        return True
    if name == "tail":
        return has(args, "--follow") or short_flag(args, "[fF]")
    if name in ("get-content", "gc"):
        return has(args, "-wait")
    if name == "gh":
        return sub == ["run", "watch"] or (sub == ["pr", "checks"] and has(args, "--watch"))
    if name in ("docker", "podman", "kubectl", "journalctl", "docker-compose"):
        logs = name == "journalctl" or "logs" in sub
        return logs and (has(args, "--follow") or short_flag(args, "f"))
    return False


def uncapped_log(command, cwd, payload, remote):
    name, args = command.name, command.args
    if limited(command):
        return False
    sub = [a.lower() for a in plain(args)[:2]]
    if name in ("docker", "podman", "kubectl", "docker-compose") and "logs" in sub:
        return not has(args, "--tail", "--since", "--since-time", "--until", "-n")
    if name == "journalctl":
        return not (has(args, "--lines", "--since", "-s", "--disk-usage", "--list-boots")
                    or any(re.match(r"-n", a) for a in args))
    if name == "gh":
        return sub == ["run", "view"] and has(args, "--log", "--log-failed")
    whole_tail = name == "tail" and re.search(r"(^| )(-n ?|--lines[= ])?\+\d", " ".join(args))
    if name not in READERS and not whole_tail:
        return False
    if name in ("get-content", "gc") and has(args, "-tail", "-totalcount", "-head", "-first", "-last"):
        return False
    for path in plain(args):
        if not common.looks_like_log(path):
            continue
        if remote:
            return True
        if common.is_scratch(path, payload, cwd):
            continue
        if common.is_long(common.normal(path, cwd)) is not False:
            return True
    return False


def is_build(command):
    name, args = command.name, command.args
    if any(a.lower() in INFO_FLAGS for a in args):
        return False
    words = [a.lower() for a in plain(args)]
    first = words[0] if words else ""
    if name in ("npx", "bunx", "uvx"):
        return program_of(words) in TEST_TOOLS
    if name in ("npm", "pnpm", "yarn", "bun"):
        if first in ("exec", "dlx", "x"):
            return program_of(words[1:]) in TEST_TOOLS
        if first in ("run", "run-script", "workspace"):
            return any(SCRIPT_WORD.match(w) for w in words[1:3])
        if first in ("ci", "i", "install", "add", "t", "test"):
            return True
        return name != "npm" and (bool(SCRIPT_WORD.match(first)) or (name == "yarn" and not args))
    if name in TEST_TOOLS:
        return not (name == "ctest" and has(args, "-n", "--show-only"))
    if re.fullmatch(r"python[\d.]*|py", name):
        if "-m" in args:
            module = args[args.index("-m") + 1:]
            return module[:1] in (["pytest"], ["unittest"], ["build"], ["tox"], ["nox"]) \
                or module[:2] == ["pip", "install"]
        return bool(words) and bool(re.search(r"(^|[\\/])(test_\w+|\w+_test|run_tests?)\.py$", words[0]))
    if name in ("pip", "pip3", "pipx"):
        return first in ("install", "wheel")
    if name == "uv":
        return first in ("sync", "build") or words[:2] == ["pip", "install"] \
            or (first == "run" and program_of(words[1:]) in TEST_TOOLS)
    if name in ("poetry", "pdm", "hatch", "pipenv"):
        return first in ("install", "build", "sync", "test") \
            or (first == "run" and program_of(words[1:]) in TEST_TOOLS)
    if name == "node":
        return has(args, "--test")
    if name in ("make", "gmake", "nmake", "just"):
        return not (has(args, "-n", "--list", "-l", "--just-print") or words == ["clean"])
    if name == "cmake":
        return has(args, "--build", "--install")
    if name in ("cargo", "go", "swift", "flutter", "dart"):
        return first in ("build", "test", "check", "clippy", "bench", "install", "vet", "archive") \
            or words[:2] in (["mod", "download"], ["pub", "get"], ["nextest", "run"])
    if name == "dotnet":
        return first in ("build", "test", "restore", "publish", "pack")
    if name in ("mvn", "mvnw", "gradle", "gradlew"):
        return bool(words)
    if name in ("docker", "podman", "nerdctl"):
        return first == "build" or words[:2] in (["compose", "build"], ["buildx", "build"], ["image", "build"])
    if name in ("bundle", "composer", "gem", "brew", "apt", "apt-get", "dnf", "yum", "winget", "choco", "scoop"):
        return first == "install"
    return False


def program_of(words):
    return shell_words.program(words[0]) if words else ""


def is_git(command, cwd, payload):
    if command.name == "gh":
        return [a.lower() for a in plain(command.args)[:2]] in (["pr", "create"], ["pr", "merge"])
    if command.name != "git":
        return False
    folder, words = git_words(command.args)
    if not words or "--dry-run" in words or "--help" in words:
        return False
    if words[0] == "commit":
        # A trial repository in a scratch folder is nobody's history
        return not common.is_scratch(folder or ".", payload, cwd)
    if words[0] == "push":
        # atlas is refused these, so they stay a decision of the main conversation
        return not risky_push(words[1:])
    return False


def risky_push(words):
    if any(re.match(r"--(force|mirror|delete|prune)", w) for w in words):
        return True
    if any(re.fullmatch(r"-[a-zA-Z]*[fd][a-zA-Z]*", w) for w in words):
        return True
    return any(re.match(r"[+:].", w) for w in plain(words))


def is_large(folder):
    """Count the entries under a folder, and stop early."""
    count, stop, waiting = 0, time.monotonic() + WALK_SECONDS, [folder]
    while waiting:
        try:
            with os.scandir(waiting.pop()) as entries:
                for entry in entries:
                    count += 1
                    if count > LARGE_TREE:
                        return True
                    if entry.is_dir(follow_symlinks=False):
                        waiting.append(entry.path)
        except OSError:
            continue
        if time.monotonic() > stop:
            return True
    return False


def sweep_roots(command):
    """The folders that a recursive search walks, or None when it is not one."""
    name, args = command.name, command.args
    lows = [a.lower() for a in args]
    if name == "find":
        if "-maxdepth" in lows:
            depth = lows[lows.index("-maxdepth") + 1:][:1]
            if depth and depth[0] in ("0", "1", "2"):
                return None
        if "-quit" in lows:
            return None
        roots = []
        for arg in args:
            if arg.startswith("-") or arg in ("(", "!"):
                break
            roots.append(arg)
        return roots or ["."]
    if name in ("grep", "egrep", "fgrep"):
        if not (short_flag(args, "[rR]") or has(args, "--recursive", "--dereference-recursive")):
            return None
        if has(args, "--quiet", "--count") or short_flag(args, "q"):
            return None
        return plain(args)[1:] or ["."]
    if name == "rg":
        if not (has(args, "--files", "--no-ignore") or short_flag(args, "u")):
            return None
        return plain(args)[0 if has(args, "--files") else 1:] or ["."]
    if name == "ls" and (short_flag(args, "R") or has(args, "--recursive")):
        return plain(args) or ["."]
    if name == "tree":
        return None if short_flag(args, "L") else plain(args) or ["."]
    if name in ("get-childitem", "gci", "ls", "dir"):
        if not any(re.match(r"-r(e(c(u(r(se?)?)?)?)?)?$", low) or low == "/s" for low in lows):
            return None
        roots, skip = [], False
        for arg in args:
            if skip:
                skip = False
            elif arg.lower() in ("-filter", "-include", "-exclude", "-erroraction", "-ea", "-depth"):
                skip = True
            elif not arg.startswith("-") and arg.lower() not in ("/s", "/b"):
                roots.append(arg)
        return roots[:1] or ["."]
    return None


def is_sweep(command, cwd, payload, remote):
    if remote:
        return False
    roots = sweep_roots(command)
    if roots is None:
        return False
    # A filter still walks the tree, but only its result reaches the conversation
    if limited(command):
        return False
    for root in roots:
        full = common.normal(root, cwd)
        if not common.is_scratch(full, payload) and os.path.isdir(full) and is_large(full):
            return True
    return False


def build_in_scratch(command, cwd, payload):
    if common.is_scratch(cwd or ".", payload):
        return True
    paths = [a for a in plain(command.args) if re.search(r"[\\/]", a) and "://" not in a]
    return bool(paths) and all(common.is_scratch(p, payload, cwd) for p in paths)


# --- The guard ---------------------------------------------------------------

def kinds(script, powershell, payload):
    """Every blocked kind in a command line, in the order found."""
    found = []
    cwd = str(payload.get("cwd") or "")
    open_loops, loop_depths = 0, []

    def add(kind):
        if kind not in found:
            found.append(kind)

    for command, remote in shell_words.parse(script, powershell):
        name = command.name
        if "do" in command.loops:
            open_loops += 1
        if command.loops:
            loop_depths.append(command.depth)
        waits = name in ("sleep", "start-sleep") or (name == "timeout" and has(command.args, "/t"))
        if waits and (open_loops > 0 or any(depth < command.depth for depth in loop_depths)):
            add(POLL)
        if name == "done":
            open_loops = max(0, open_loops - 1)
        if name in ("cd", "pushd", "set-location", "sl", "chdir", "push-location") and not remote:
            target = [a for a in plain(command.args) if a.lower() != "/d"]
            if target:
                cwd = common.normal(target[0], cwd)
            continue
        if not name:
            continue
        if is_wait(command):
            add(POLL)
        elif uncapped_log(command, cwd, payload, remote):
            add(LOG)
        if not remote and is_build(command) and not build_in_scratch(command, cwd, payload):
            add(BUILD)
        if not remote and is_git(command, cwd, payload):
            add(GIT)
        if is_sweep(command, cwd, payload, remote):
            add(SWEEP)
    return found


def check(payload):
    if not common.is_main(payload) or payload.get("tool_name") not in ("Bash", "PowerShell"):
        return None
    script = (payload.get("tool_input") or {}).get("command")
    if not isinstance(script, str) or not script.strip():
        return None
    found = kinds(script, payload["tool_name"] == "PowerShell", payload)
    if inline_marker(script):
        found = [kind for kind in found if not common.was_blocked(payload, kind)]
    if not found:
        return None
    # Without a saved block INLINE=1 could never work, so let the command run
    if not all([common.mark_blocked(payload, kind) for kind in found]):
        return None
    return common.deny("\n".join([" ".join(MESSAGES[kind] for kind in found), INLINE_NOTE]))
