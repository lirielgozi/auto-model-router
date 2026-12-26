"""Limits for the agents of this plugin, and for no other agent.

Neither agent can run destructive commands, which includes a force push and
deleting a branch. argus only checks, so it also cannot commit, push, publish
or write files through the shell. Files in the system temp folder and in the
session's scratchpad are free to write.
"""
import re

import common
import shell_words
from command_guard import git_words, has, plain, risky_push, short_flag

DELETERS = {"rm", "rmdir", "del", "erase", "rd", "ri", "remove-item", "unlink", "shred", "clear-content",
            "clc", "truncate"}
ALWAYS = {"dd", "diskpart", "format", "format-volume", "clear-disk", "shutdown", "reboot", "poweroff",
          "halt", "stop-computer", "restart-computer"}
WRITERS = {"tee", "touch", "set-content", "sc", "add-content", "ac", "out-file", "tee-object",
           "new-item", "ni", "export-csv", "export-clixml"}
COPIERS = {"cp", "mv", "copy", "move", "copy-item", "move-item", "cpi", "mi", "install", "ln", "rsync", "scp"}
PATH_OPTIONS = ("-path", "-literalpath", "-filepath", "-destination", "-outfile")
NOWHERE = {"/dev/null", "$null", "nul", "/dev/stdout", "/dev/stderr", "/dev/tty", "nul:"}
SQL = re.compile(r"\b(drop\s+(table|database|schema|index|view|user|role)|truncate\s+table|delete\s+from)\b", re.I)
CODE_DELETES = re.compile(r"rmtree|os\.(remove|unlink|rmdir)|\.unlink\(|\.rmdir\(|rmSync|unlinkSync|rmdirSync"
                          r"|fs\.(rm|unlink|rmdir)\b|FileUtils\.rm|File\.delete")
CODE_WRITES = re.compile(r"write_text|write_bytes|writeFile|appendFile|createWriteStream|File\.write"
                         r"|open\([^)]*['\"][rbt]*[wax][bt+]*['\"]|shutil\.(copy|move)|os\.(rename|replace)\(")


def targets(command):
    """The paths a PowerShell or Unix file command works on."""
    args, found, index = command.args, [], 0
    while index < len(args):
        low = args[index].lower()
        if low in PATH_OPTIONS and index + 1 < len(args):
            found.append(args[index + 1])
            index += 2
        elif low in ("-value", "-itemtype", "-encoding", "-inputobject", "-erroraction", "-ea",
                     "-type", "-name", "-filter", "-include", "-exclude", "-m", "--mode") and index + 1 < len(args):
            index += 2
        elif low.startswith("-") or re.fullmatch(r"/[a-z]", low):
            index += 1
        else:
            found.append(args[index])
            index += 1
    return found


def all_temp(paths, payload, cwd):
    """Every path is inside the temp folder, and none could match all of it."""
    if not paths or payload.get("remote"):
        return False
    for path in paths:
        full = common.normal(path, cwd)
        if "$" in path or "`" in path or not common.in_temp(full, payload):
            return False
        roots = common.temp_roots(payload)
        inside = max((len(r) for r in roots if full.lower().startswith(r + "/")), default=0)
        if re.match(r"[*?\[]", full[inside + 1:]):
            return False
    return True


def destroys(command, payload, cwd):
    """A short name for what is destroyed, or an empty string."""
    name, args = command.name, command.args
    lows = [a.lower() for a in args]
    sub = [a.lower() for a in plain(args)]
    if name in ALWAYS or name.startswith("mkfs"):
        return name
    if name in DELETERS:
        return "" if all_temp(targets(command), payload, cwd) else "deleting files"
    if name == "find" and ("-delete" in lows or any(a in ("rm", "shred", "unlink") for a in lows)):
        return "deleting files"
    if name == "rsync" and has(args, "--delete", "--remove-source-files"):
        return "deleting files"
    if name == "git":
        return git_destroys(git_words(args)[1])
    if name == "gh":
        if sub[1:2] == ["delete"] or has(args, "--delete-branch") or \
                (sub[:2] in (["pr", "merge"], ["pr", "close"]) and short_flag(args, "d")):
            return "deleting on GitHub"
        if sub[:2] == ["pr", "merge"] and has(args, "--admin"):
            return "merging past the checks"
    if name in ("gh", "curl", "wget", "invoke-restmethod", "irm", "invoke-webrequest", "iwr"):
        if "delete" in lows or any(re.fullmatch(r"-xdelete|--(method|request)=delete", a) for a in lows):
            return "a DELETE request"
    if name in ("terraform", "tofu"):
        if "destroy" in sub or has(args, "-destroy", "--destroy") or sub[:2] == ["state", "rm"]:
            return "destroying infrastructure"
    if name in ("kubectl", "oc", "helm", "gcloud", "az", "doctl", "flyctl", "fly", "heroku", "vercel", "firebase"):
        if any(re.match(r"(delete|destroy|uninstall|drain|remove|rm)$", w) for w in sub[:6]):
            return "deleting remote resources"
    if name == "aws":
        if any(re.match(r"(delete|terminate|remove|purge|deregister)-", w) for w in sub[:3]) \
                or sub[:2] in (["s3", "rm"], ["s3", "rb"]) or has(args, "--delete"):
            return "deleting remote resources"
    if name in ("docker", "podman", "nerdctl", "docker-compose"):
        if any(w in ("rm", "rmi", "prune", "kill") for w in sub[:3]) or \
                ("down" in sub[:2] and (short_flag(args, "v") or has(args, "--volumes", "--rmi"))):
            return "deleting containers or images"
    if name in ("npm", "pnpm", "yarn") and sub[:1] == ["unpublish"]:
        return "unpublishing a package"
    if name in ("psql", "mysql", "mariadb", "sqlite3", "sqlcmd", "mongosh", "bq"):
        if SQL.search(" ".join(args) + " " + command.heredoc):
            return "deleting data"
    if CODE_DELETES.search(inline_code(command)):
        return "deleting files from code"
    return ""


def git_destroys(words):
    if not words:
        return ""
    verb, rest = words[0], words[1:]
    flags = "".join(a[1:] for a in rest if re.fullmatch(r"-[a-zA-Z]+", a))
    if verb == "push" and risky_push(rest):
        return "a force push or a remote delete"
    if verb == "branch" and (set("dD") & set(flags) or "--delete" in rest):
        return "deleting a branch"
    if verb == "tag" and ("d" in flags or "--delete" in rest):
        return "deleting a tag"
    if verb == "reset" and "--hard" in rest:
        return "a hard reset"
    if verb in ("clean", "restore", "filter-branch", "filter-repo") and "--staged" not in rest:
        return "discarding files"
    if verb in ("checkout", "switch"):
        if "f" in flags or "--" in rest or "." in rest or has(rest, "--force", "--discard-changes"):
            return "discarding changes"
    if verb == "stash" and rest[:1] in (["drop"], ["clear"]):
        return "deleting a stash"
    if verb in ("worktree", "remote") and rest[:1] in (["remove"], ["rm"]):
        return "removing a " + verb
    if verb == "rm" or (verb == "update-ref" and "d" in flags) or (verb == "reflog" and rest[:1] in (["expire"], ["delete"])):
        return "deleting from the repository"
    return ""


def inline_code(command):
    """Program text given on the command line or in a here document."""
    if not re.fullmatch(r"python[\d.]*|py|node|deno|bun|ruby|perl|php", command.name):
        return ""
    code = command.heredoc
    for index, arg in enumerate(command.args):
        if re.fullmatch(r"-[a-zA-Z]*[cepr]|--eval|--print", arg):
            code += "\n" + " ".join(command.args[index + 1:index + 2])
    return code


def writes(command, payload, cwd):
    """True when a file outside the temp folders would be written."""
    name, args = command.name, command.args
    for operator, target in command.redirects:
        if ">" in operator and target.lower() not in NOWHERE and not all_temp([target], payload, cwd):
            return True
    paths = targets(command)
    if name in WRITERS:
        if name in ("new-item", "ni") and "directory" in [a.lower() for a in args]:
            return False
        if name in ("set-content", "sc", "add-content", "ac"):
            paths = paths[:1]
        return bool(paths) and not all_temp(paths, payload, cwd)
    if name in COPIERS:
        return not all_temp(paths[-1:], payload, cwd)
    if name in ("sed", "perl", "ruby") and any(re.match(r"-[a-zA-Z]*i|--in-place", a) for a in args):
        return True
    if name == "patch" or (name == "git" and git_words(args)[1][:1] in (["apply"], ["am"])):
        return True
    if name in ("curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod", "irm"):
        for index, arg in enumerate(args[:-1]):
            if arg in ("-o", "-O", "--output", "--output-document") or arg.lower() == "-outfile":
                if args[index + 1].lower() not in NOWHERE and args[index + 1] != "-" \
                        and not all_temp([args[index + 1]], payload, cwd):
                    return True
    return bool(CODE_WRITES.search(inline_code(command)))


def publishes(command):
    """Commits, or sends something out."""
    sub = [a.lower() for a in plain(command.args)[:2]]
    if command.name == "gh":
        return sub[1:] in (["merge"], ["create"], ["edit"], ["comment"], ["close"], ["reopen"], ["review"], ["rerun"])
    if command.name == "git":
        return git_words(command.args)[1][:1] in (["commit"], ["push"])
    return (command.name in ("npm", "pnpm", "yarn", "cargo", "poetry") and sub[:1] == ["publish"]) or \
        (command.name in ("docker", "podman") and sub[:1] == ["push"])


def reason(agent, script, powershell, payload):
    cwd = str(payload.get("cwd") or "")
    for command, remote in shell_words.parse(script, powershell):
        if command.name in ("cd", "pushd", "set-location", "sl", "push-location") and not remote:
            target = plain(command.args)
            if target:
                cwd = common.normal(target[0], cwd)
            continue
        # A path on another machine is never this machine's temp folder
        where = dict(payload, remote=True) if remote else payload
        what = destroys(command, where, cwd)
        if what:
            return "%s does not run this: %s." % (agent, what)
        if agent != "argus":
            continue
        if publishes(command):
            return "argus does not commit, push, merge or publish."
        if not remote and writes(command, where, cwd):
            return "argus does not write files through the shell. Only the temp folder and the " \
                   "scratchpad are open to it."
    return ""


def check(payload):
    agent = common.own_agent(payload)
    if not agent or payload.get("tool_name") not in ("Bash", "PowerShell", "Monitor"):
        return None
    script = (payload.get("tool_input") or {}).get("command")
    if not isinstance(script, str):
        return None
    why = reason(agent, script, payload["tool_name"] == "PowerShell", payload)
    if not why:
        return None
    return common.deny(why + " Do not look for another way. Stop and report the command to the caller.")
