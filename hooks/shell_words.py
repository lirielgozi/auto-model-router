"""Splits a Bash or PowerShell command line into the simple commands in it.

This is not a full shell parser. It knows quotes, escapes, comments, here
documents, redirects, substitutions and blocks, which is enough to tell a
command that runs from text that only mentions one.
"""
import os
import re

WRAPPERS = {"sudo", "env", "command", "exec", "nohup", "time", "nice", "timeout", "stdbuf",
            "xargs", "builtin", "gtimeout", "doas", "setsid", "winpty"}
# Options of the wrappers that take the next word as their value
WRAPPER_VALUES = {"-u", "-g", "-n", "-I", "-P", "-L", "-s", "-k", "-d", "-C", "-a", "-i{}"}
KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}", "fi", "esac", "try"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
POWERSHELLS = {"powershell", "pwsh"}
MAX_DEPTH = 5


class Command:
    """One simple command."""

    def __init__(self, depth):
        self.words = []        # every word, quotes removed
        self.redirects = []    # (operator, target)
        self.subs = []         # scripts inside $( ) and backticks
        self.heredoc = ""      # text of its here document
        self.assigned = {}     # NAME=value in front of it
        self.loops = set()     # loop words that open here
        self.depth = depth     # how many blocks are open around it
        self.sep = ""          # what ends it: | ; && || & newline ( ) { }
        self.name = ""         # program name, lower case, no folder and no .exe
        self.args = []
        self.piped_to = []     # names of the later commands in the same pipeline
        self.pipe_next = None

    def text(self):
        return " ".join(self.words)


def lex(script, powershell=False):
    """The raw commands of a script, before names are worked out."""
    out, waiting = [], []
    depth = 0
    current = Command(depth)
    word, quoted = None, False
    i, n = 0, len(script)

    def end_word():
        nonlocal word, quoted
        if word is not None:
            last = current.redirects[-1] if current.redirects else None
            if last and last[1] is None:
                current.redirects[-1] = (last[0], word)
                if last[0] in ("<<", "<<-"):
                    waiting.append((current, word, last[0] == "<<-"))
            else:
                current.words.append(word)
        word, quoted = None, False

    def end_command(sep):
        nonlocal current
        end_word()
        current.sep = sep
        if current.words or current.redirects or current.subs:
            out.append(current)
        elif out and sep in "\n;" and not out[-1].sep:
            out[-1].sep = sep
        current = Command(depth)

    def matching(start, opening, closing):
        """Index after the bracket that closes the one before start."""
        level, j, quote = 1, start, ""
        while j < n:
            c = script[j]
            if quote:
                if c == quote:
                    quote = ""
                elif c == ("`" if powershell else "\\") and quote == '"':
                    j += 1
            elif c in "'\"":
                quote = c
            elif c == opening:
                level += 1
            elif c == closing:
                level -= 1
                if not level:
                    return j + 1
            j += 1
        return n

    while i < n:
        c = script[i]
        pair = script[i:i + 2]
        escape = "`" if powershell else "\\"

        if c == escape:
            if pair[1:] == "\n":
                i += 2
            elif script[i + 1:i + 3] == "\r\n":
                i += 3
            else:
                word = (word or "") + pair[1:]
                i += 2
            continue
        if powershell and pair in ("@'", '@"') and re.match(r"[ \t]*\r?\n", script[i + 2:]):
            end = script.find("\n" + pair[::-1], i)
            end = n if end < 0 else end
            word = (word or "") + script[i + 2:end].strip("\r\n")
            i = end + 3
            continue
        if c == "'":
            end = script.find("'", i + 1)
            end = n if end < 0 else end
            word, quoted = (word or "") + script[i + 1:end], True
            i = end + 1
            continue
        if c == '"':
            word, quoted = word or "", True
            i += 1
            while i < n and script[i] != '"':
                if script[i] == escape and i + 1 < n:
                    # Bash keeps the backslash before most letters, as in "C:\new"
                    keep = not powershell and script[i + 1] not in '$`"\\\n'
                    word += script[i:i + 2] if keep else script[i + 1]
                    i += 2
                elif script[i:i + 2] == "$(":
                    end = matching(i + 2, "(", ")")
                    current.subs.append(script[i + 2:end - 1])
                    word += script[i:end]
                    i = end
                elif script[i] == "`" and not powershell:
                    end = script.find("`", i + 1)
                    end = n if end < 0 else end
                    current.subs.append(script[i + 1:end])
                    i = end + 1
                else:
                    word += script[i]
                    i += 1
            i += 1
            continue
        if pair == "$(" and script[i:i + 3] != "$((" or (not powershell and pair in ("<(", ">(")):
            end = matching(i + 2, "(", ")")
            current.subs.append(script[i + 2:end - 1])
            word = (word or "") + script[i:end]
            i = end
            continue
        if pair == "${":
            end = script.find("}", i)
            end = n if end < 0 else end + 1
            word = (word or "") + script[i:end]
            i = end
            continue
        if c == "`":  # Bash only, PowerShell was handled as the escape
            end = script.find("`", i + 1)
            end = n if end < 0 else end
            current.subs.append(script[i + 1:end])
            word = (word or "") + script[i:end + 1]
            i = end + 1
            continue
        if powershell and pair == "<#":
            end = script.find("#>", i)
            i = n if end < 0 else end + 2
            continue
        if c == "#" and word is None:
            end = script.find("\n", i)
            i = n if end < 0 else end
            continue
        found = re.match(r"&>>?|<<<|<<-?|[<>]&\d*-?|>>|>\||[<>]", script[i:])
        if found:
            operator = found.group(0)
            stream = ""
            if word is not None and not quoted and re.fullmatch(r"\d|\*", word):
                stream, word = word.strip("1*"), None  # 2> is kept apart from >
            end_word()
            i += len(operator)
            if re.fullmatch(r"[<>]&(\d+-?|-)", operator):
                continue  # 2>&1 joins streams and writes no file
            current.redirects.append((stream + operator, None))
            continue
        if c == "\n":
            end_command("\n")
            i += 1
            for owner, mark, tabs in waiting:
                lines = []
                while i < n:
                    end = script.find("\n", i)
                    end = n if end < 0 else end
                    line = script[i:end].rstrip("\r")
                    i = end + 1
                    if (line.lstrip("\t") if tabs else line) == mark:
                        break
                    lines.append(line)
                owner.heredoc = "\n".join(lines)
            waiting.clear()
            continue
        if c in ";&|":
            size = 2 if pair in ("&&", "||", ";;", "|&") else 1
            end_command("|" if pair == "|&" else script[i:i + size])
            i += size
            continue
        if c in "()" or (powershell and c in "{}"):
            if not powershell and c == "(" and word is not None:
                word += c  # name() or an array
                i += 1
                continue
            end_command(c)
            if c == "{":
                depth += 1
            elif c == "}":
                depth = max(0, depth - 1)
            current.depth = depth
            i += 1
            continue
        if c in " \t\r":
            end_word()
            i += 1
            continue
        word = (word or "") + c
        i += 1
    end_command("")
    for command in out:
        command.redirects = [(op, target or "") for op, target in command.redirects]
    return out


def program(word):
    name = re.split(r"[\\/]", word.strip())[-1].lower()
    return re.sub(r"\.(exe|cmd|bat|ps1|com)$", "", name)


def split_command(words):
    """(assignments, words without assignments, keywords and wrappers, loop words)."""
    words, assigned, loops = list(words), {}, set()
    while words:
        first = words[0]
        low = first.lower()
        found = re.match(r"^([A-Za-z_]\w*)=(.*)$", first, re.S)
        if found:
            assigned[found.group(1)] = found.group(2)
            words.pop(0)
        elif re.match(r"^\$[\w:]+$", first) and len(words) > 1 and words[1] == "=":
            if len(words) == 3:
                assigned[first[1:]] = words[2]
            words = words[2:]
        elif low in KEYWORDS:
            if low in ("while", "until", "do"):
                loops.add(low)
            words.pop(0)
        elif low in ("for", "foreach", "foreach-object", "%"):
            loops.add("for")
            return assigned, words, loops
        elif low in ("export", "local", "readonly", "declare") and len(words) > 1:
            words.pop(0)
        elif low in ("time", "nohup") and len(words) == 1:
            return assigned, words, loops
        elif program(first) in WRAPPERS and len(words) > 1:
            wrapper = program(first)
            rest = words[1:]
            if wrapper == "command" and rest[0] in ("-v", "-V"):
                return assigned, words, loops
            if wrapper == "timeout" and any(w.lower() == "/t" for w in rest):
                return assigned, words, loops  # the wait command of Windows
            while rest and (rest[0].startswith("-") or re.match(r"^\w+=", rest[0])):
                option = rest.pop(0)
                if option in WRAPPER_VALUES and rest:
                    rest.pop(0)
            if wrapper in ("timeout", "gtimeout") and rest:
                rest.pop(0)
            if not rest:
                return assigned, words, loops
            words = rest
        else:
            break
    return assigned, words, loops


def expand(word, names):
    """Fill in the variables whose value is known. The others stay as written."""
    def value(found):
        name = next(g for g in found.groups() if g)
        name = name[4:] if name.lower().startswith("env:") else name
        for key in (name, name.lower(), name.upper()):
            if key in names:
                return names[key]
        return found.group(0)
    return re.sub(r"\$\{((?:env:)?\w+)\}|\$((?:env:)?\w+)|%(\w+)%", value, word, flags=re.I)


def known_names():
    names = {}
    for name in ("HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP"):
        if os.environ.get(name):
            names[name] = os.environ[name]
    names.setdefault("HOME", os.path.expanduser("~"))
    names.setdefault("TMPDIR", "/tmp")
    return names


def inner_scripts(command):
    """Scripts that this command hands to another shell: (text, powershell, remote)."""
    found = []
    name, args = command.name, command.args
    lows = [a.lower() for a in args]
    if name in SHELLS:
        for index, arg in enumerate(args):
            if re.fullmatch(r"-[a-z]*c", arg) and index + 1 < len(args):
                found.append((args[index + 1], False, False))
                break
        if command.heredoc:
            found.append((command.heredoc, False, False))
    elif name in POWERSHELLS:
        for index, arg in enumerate(lows):
            if arg in ("-command", "-c", "/c", "/command"):
                found.append((" ".join(args[index + 1:]), True, False))
                break
    elif name == "cmd":
        for index, arg in enumerate(lows):
            if arg.strip("/") in ("c", "k"):
                found.append((" ".join(args[index + 1:]), True, False))
                break
    elif name in ("eval", "invoke-expression", "iex"):
        found.append((" ".join(args), name != "eval", False))
    elif name == "ssh":
        rest = list(args)
        while rest and rest[0].startswith("-"):
            option = rest.pop(0)
            if len(option) == 2 and option[1] in "bcDEeFIiJLlmOopQRSWw" and rest:
                rest.pop(0)
        if len(rest) > 1:
            found.append((" ".join(rest[1:]), False, True))
        elif rest and command.heredoc:
            found.append((command.heredoc, False, True))
    return found


def parse(script, powershell=False, names=None, level=0):
    """Every command in a script as (command, remote), with inner scripts too."""
    names = known_names() if names is None else names
    result = []
    commands = lex(script, powershell)
    for index, command in enumerate(commands):
        assigned, words, command.loops = split_command(command.words)
        for key, value in assigned.items():
            if re.search(r"mktemp|New-TemporaryFile|GetTempPath", value, re.I):
                value = "/tmp/made-by-mktemp"
            assigned[key] = expand(value, names)
        command.assigned = assigned
        if not words or powershell:
            names.update(assigned)
        words = [expand(w, names) for w in words]
        command.redirects = [(op, expand(t, names)) for op, t in command.redirects]
        command.name = program(words[0]) if words else ""
        command.args = words[1:]
        if command.sep == "|" and index + 1 < len(commands):
            command.pipe_next = commands[index + 1]
    for command in commands:
        following, step = command.pipe_next, 0
        while following is not None and step < 20:
            command.piped_to.append(following)
            following, step = following.pipe_next, step + 1
    for command in commands:
        result.append((command, False))
        if level >= MAX_DEPTH:
            continue
        for text in command.subs:
            result += parse(text, powershell, dict(names), level + 1)
        for text, inner_powershell, remote in inner_scripts(command):
            result += [(c, r or remote)
                       for c, r in parse(text, inner_powershell, dict(names), level + 1)]
    return result
