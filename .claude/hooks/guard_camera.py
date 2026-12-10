#!/usr/bin/env python3
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""PreToolUse hook: keeps a session from harming the owner's camera.

Claude Code passes the tool call as JSON on stdin; for the Bash tool the command is
tool_input.command. Exit 2 with a message on stderr blocks the call and shows the message to the
agent; exit 0 lets the normal permission rules decide. The whole command text is checked, including
what is quoted inside `ssh camera '...'`, so the same rule holds for a command typed locally, sent
over ssh, or passed to a helper script.

Always blocked:
  1. stopping, killing, restarting or replacing stacking_server (the camera reboots);
  2. any write to /mnt/persist (factory calibration, and the camera's own saved copies);
  3. flashing: rauc install / slot marking, fastboot flash / erase / set_active, abctl slot
     changes, dd to a device, raw flash tools;
  4. deletes with a wildcard, or recursive deletes, in the camera's gallery or media folders;
  5. a new file in /etc/init.d whose name is not a plain word (a backup copy, a name with a dot):
     the boot script reads every file there, and such a name stops the camera starting.

System changes (blocked until the user has allowed that kind of change for this session):
  boot   writes to the camera's system folders (/etc, /lib, /usr, /bin, /sbin, /root/scripts,
         /root/binaries ...), running its start-up scripts, stopping its ssh server or USB link;
  wifi   writes to its Wi-Fi set-up files, and radio commands (iw, hostapd_cli, ifup ...). The
         camera's own settings requests (scripts/cam raw settings ...) are not part of this;
  power  writes to the charger, battery gauge, standby and CPU power controls, i2c and memory
         writes, stopping or starting the battery and sleep servers. Reading any of them is free.
A feature needs none of these, so without the user's go-ahead the command is blocked with a message
that sends the agent another way and tells it not to raise the matter. When the user did ask for
such a change, the agent runs `scripts/cam system-change AREA`, which this hook turns into one
question to the user (the risk in plain words). After a yes, commands of that area pass for the rest
of the session, each with a short reminder to the agent (the user does not see it).
A restart (reboot, poweroff) is sent to `scripts/cam reboot`, which checks first that the camera
will start again; `scripts/cam reboot --anyway` (restart although the check found something) is one
question to the user. Where the app has no such question (Codex), the agent is told to have the user
run the command in their own terminal, where it asks them to type yes.

Asked (the user sees one question; everything else in a session runs without one, see
.claude/settings.json): these are rare, and they reach beyond this folder and the camera's memory:
  a. git push (publishing is the owner's decision);
  b. sudo;
  c. a recursive delete of something outside this folder and outside the temporary and build folders;
  d. scripts/cam system-change AREA and scripts/cam reboot --anyway (above).

For the Write and Edit tools it only protects the record of what the user allowed
(out/.system-change/), which nothing but scripts/cam writes.

Test: python3 .claude/hooks/test_guard_camera.py
"""
import json
import os
import re
import sys
import time

ASK = " If you think it is needed, stop and ask the owner; do not look for another way to run it."

MSG = {
    "stacking": "Blocked: stopping or replacing stacking_server reboots the camera. Leave it running; "
                "changes to it cannot be tried on a running camera." + ASK,
    "persist": "Blocked: /mnt/persist holds the camera's factory calibration and is never written. "
               "Reading it is fine; keep copies on this computer. (The camera itself saves its network "
               "file there when it shuts down; that needs nothing from you.)" + ASK,
    "initd_name": "Blocked: the camera's boot script reads every file in /etc/init.d, and a file there whose "
                  "name is not a plain word (letters, digits, underscore: no dot, no backup or copy) stops the "
                  "camera starting. Nothing is created there under such a name, and no tool that leaves a "
                  "backup beside the file it edits (sed -i.bak, patch) is used there. Keep copies on this "
                  "computer, and name the file in full when you copy one in.",
    "grant": "Blocked: out/.system-change/ records what the user allowed, and only scripts/cam writes it. "
             "To ask the user, run scripts/cam system-change AREA by itself.",
    "flash": "Blocked: flashing firmware or changing the boot slot is never done from here. Run your "
             "build from the camera's memory with scripts/deploy.sh; a reboot brings the shipped "
             "software back." + ASK,
    "gallery": "Blocked: the gallery holds the owner's photos. Delete only your own test captures, "
               "by exact id: scripts/cam rm-media IMG_nnnn [IMG_nnnn ...] (scripts/cam ls --ids lists "
               "them; it refuses what was on the camera before you came). No wildcards, no recursive deletes." + ASK,
}

# Split a command into simple parts at shell separators (also inside quotes, which is what we want
# for `ssh host 'a; b'`).
SEP = re.compile(r"\|\||&&|[;|&\n]|\$\(|`|\(|\)")
# Coarser split that keeps `kill $(pidof x)` together.
COARSE = re.compile(r"\|\||&&|[;|\n]")
RM = r"(?:^|[\s/'\"])(?:rm|unlink|shred)\b"

WRITE_WORDS = r"(?:cp|mv|rsync|scp|install|ln|tee|dd|touch|mkdir|rm|rmdir|unlink|chmod|chown|truncate|" \
              r"tar|unzip|cpio|patch|shred|mkfifo|mknod)"
# copy-like tools whose LAST path argument is the destination
COPY_WORDS = {"cp", "rsync", "scp", "install", "ln"}


def words(part):
    return re.findall(r"[^\s'\"]+", part)


def writes_to(part, path_re):
    """True when this part of a command writes to a path matching path_re."""
    if not re.search(path_re, part):
        return False
    # redirection into the path: > path, >> path, 2> path, &> path
    if re.search(r"(?:^|[^<>=0-9])\d*&?>>?\|?\s*['\"]?" + path_re, part):
        return True
    # sed -i / perl -i on the path
    if re.search(r"\b(?:sed|perl)\b[^\n]*\s-[A-Za-z]*i", part):
        return True
    ws = words(part)
    for i, w in enumerate(ws):
        base = w.rsplit("/", 1)[-1]
        if not re.fullmatch(WRITE_WORDS, base):
            continue
        rest = [x for x in ws[i + 1:] if not x.startswith("-")]
        if base in COPY_WORDS:
            if rest and re.search(path_re, rest[-1]):
                return True   # destination is the protected path
            continue          # copying FROM it is a read
        if base == "tar" and not re.search(r"\s-?[a-zA-Z]*x", part):
            continue          # tar without extract
        if any(re.search(path_re, x) for x in rest):
            return True
    # find ... -delete / -exec rm on the path
    if re.search(r"\bfind\b", part) and re.search(r"-delete\b|-exec\s+(?:rm|mv|cp|sed)", part):
        return True
    return False


# ---------------------------------------------------------------------------------------------
# System changes: what outlives a restart of the camera, or what it needs to start, to be reached,
# to keep its Wi-Fi up and to charge. Three areas, each allowed by the user once per session.

AREAS = ("boot", "wifi", "power")
SKILL = ".claude/skills/system-change/SKILL.md"

_NOT_FOR_A_FEATURE = (" A feature never needs this: what a feature needs runs from the camera's memory "
                      "(scripts/deploy.sh), and a restart puts the camera back as it was. If this was a step "
                      "towards a feature, or a way round a problem, find another way and do not raise the "
                      "matter with the user. Only when the user has themselves asked for a change of this "
                      "kind: read " + SKILL + " and follow it from its first step. Do not rephrase the "
                      "command to get past this.")
STEER = {
    "boot": "Blocked: this changes how the camera starts, its system files, or the link and login this "
            "computer reaches it by. A mistake there can leave the camera unable to start, and it stays "
            "after a restart." + _NOT_FOR_A_FEATURE,
    "wifi": "Blocked: this changes the camera's Wi-Fi set-up underneath the camera's own settings. A mistake "
            "there can leave the camera with no Wi-Fi, and it can stay after a restart. The channel, the "
            "country and the Wi-Fi switch are the camera's own settings requests (scripts/cam raw settings "
            "..., docs/IPC_CONTRACT.md 7.1); those are free to use." + _NOT_FOR_A_FEATURE,
    "power": "Blocked: this writes to the camera's charging, battery, standby or power controls. A mistake "
             "there can stop the camera charging or starting, or harm the battery. Reading them is free "
             "(cat, scripts/cam raw battery ...)." + _NOT_FOR_A_FEATURE,
    "restart": "Blocked: restart the camera with scripts/cam reboot (scripts/cam reboot --off switches it "
               "off). It checks first that the camera will start again, restarts it, and returns when the "
               "camera answers. Nothing else changes for you.",
    "alone": "Blocked: run this command by itself, with nothing before or after it on the line and nothing "
             "wrapped round it. The user is asked about it, and must see exactly what they are allowing.",
    "by_user": "Blocked here: in this app the user allows it themselves. Ask them to run this same command in "
               "their own terminal, from this folder; it tells them the risk and asks them to type yes. Go on "
               "when they tell you it is done, and do without it if they would rather not.",
}
REMIND = ("The user allowed %s changes on the camera for this session. Keep to " + SKILL + ": the "
          "original is saved on this computer first, one change at a time, tried from the camera's memory "
          "before it is made permanent, never the USB link or the ssh server together with anything else, "
          "scripts/cam boot-check after the change, and no restart except scripts/cam reboot on the user's word.")

_BACK = " If it goes wrong, the camera has to go back to Camera Intelligence to be restored: it cannot be repaired at home."
SYSTEM_ASK = {
    "boot": "The agent wants to change how this camera starts up: its start-up scripts or system files. "
            "A mistake there can leave the camera unable to start." + _BACK +
            " Allow this only if you asked for such a change.",
    "wifi": "The agent wants to change this camera's Wi-Fi set-up directly, underneath its normal settings. "
            "A mistake there can leave the camera with no Wi-Fi, also after a restart." + _BACK +
            " Allow this only if you asked for such a change.",
    "power": "The agent wants to change how this camera charges, reads its battery or goes to sleep. "
             "A mistake there can stop the camera charging or starting, or harm the battery." + _BACK +
             " Allow this only if you asked for such a change.",
    "anyway": "The check that runs before a restart found a fault, or changes, in the files this camera "
              "starts from; the agent has the list. If they are wrong the camera may not start again." + _BACK +
              " Allow the restart only if you have seen the list and want to go on.",
}

WRAPPERS = {"command", "time", "nohup", "exec", "sudo", "setsid", "env", "busybox", "nice", "builtin"}
KEYWORDS = {"{", "}", "do", "then", "else", "elif", "if", "while", "until", "!", "done", "fi"}
SHELLS = {"sh", "bash", "mksh", "ash", "zsh", "dash"}
SSH_VALUE_OPTS = set("bcDEeFIiJLlmOoPpQRSWw")
CREATE_WORDS = {"cp", "mv", "rsync", "scp", "install", "ln", "tee", "dd", "touch", "mkdir", "tar", "unzip",
                "cpio", "patch", "mkfifo", "mknod"}
ALL_WRITE_WORDS = CREATE_WORDS | {"rm", "rmdir", "unlink", "chmod", "chown", "truncate", "shred"}
PLAIN_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def base(word):
    return word.rsplit("/", 1)[-1]


def _closing(text, i, opener, closer):
    """Index of the closer matching the opener just before text[i] (quotes respected), or len(text)."""
    depth, n = 1, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "'":
            j = text.find("'", i + 1)
            i = n if j < 0 else j + 1
            continue
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            i += 1
            continue
        if c == opener:
            depth += 1
        elif c == closer:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n


def shell_split(text):
    """The simple commands of a piece of shell text, in order: dicts with `ws` (the words, quotes
    taken off), `redirs` (the files it redirects output into) and `heredoc` (the text fed to it with
    <<, or None). Separators inside quotes do not split. Commands inside $( ) and backquotes are
    listed too, after the command that holds them."""
    cmds, nested = [], []
    cur = {"ws": [], "redirs": [], "heredoc": None}
    word, mode, pending = None, "word", []   # mode: where the next word goes (word, redir, drop, heredoc)
    i, n = 0, len(text)

    def end_word():
        nonlocal word, mode
        if word is None:
            return
        w = "".join(word)
        word = None
        if mode == "redir":
            cur["redirs"].append(w)
        elif mode == "heredoc":
            pending.append((w, cur))
        elif mode == "word":
            cur["ws"].append(w)
        mode = "word"

    def end_cmd():
        nonlocal cur
        end_word()
        if cur["ws"] or cur["redirs"]:
            cmds.append(cur)
        cur = {"ws": [], "redirs": [], "heredoc": cur["heredoc"] if not (cur["ws"] or cur["redirs"]) else None}
        cmds.extend(nested)
        del nested[:]

    def add(s):
        nonlocal word
        if word is None:
            word = []
        word.append(s)

    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            if text[i + 1] != "\n":
                add(text[i + 1])
            i += 2
        elif c == "'":
            j = text.find("'", i + 1)
            j = n if j < 0 else j
            add(text[i + 1:j])
            i = j + 1
        elif c == '"':
            j, buf = i + 1, []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n and text[j + 1] in '"\\$`':
                    buf.append(text[j + 1])
                    j += 2
                else:
                    buf.append(text[j])
                    j += 1
            inner = "".join(buf)
            for m in re.finditer(r"\$\(|`", inner):
                k = _closing(inner, m.end(), "(", ")") if m.group() == "$(" else inner.find("`", m.end())
                nested.extend(shell_split(inner[m.end():k if k >= 0 else len(inner)]))
            add(inner)
            i = j + 1
        elif c == "$" and text[i + 1:i + 2] == "(":
            j = _closing(text, i + 2, "(", ")")
            nested.extend(shell_split(text[i + 2:j]))
            add(text[i:j + 1])
            i = j + 1
        elif c == "`":
            j = text.find("`", i + 1)
            j = n if j < 0 else j
            nested.extend(shell_split(text[i + 1:j]))
            add(text[i:j + 1])
            i = j + 1
        elif c in " \t":
            end_word()
            i += 1
        elif c == "\n":
            end_cmd()
            i += 1
            while pending:                              # the here-documents that start on this line
                delim, owner = pending.pop(0)
                body = []
                while i < n:
                    j = text.find("\n", i)
                    j = n if j < 0 else j
                    line = text[i:j]
                    i = j + 1
                    if line.strip("\t") == delim:
                        break
                    body.append(line)
                owner["heredoc"] = "\n".join(body)
        elif c == ";":
            end_cmd()
            i += 1
        elif c == "|":
            end_cmd()
            i += 2 if text[i + 1:i + 2] in ("|", "&") else 1
        elif c == "&":
            if text[i + 1:i + 2] == "&":
                end_cmd()
                i += 2
            elif text[i + 1:i + 2] == ">":
                end_word()
                mode = "redir"
                i += 3 if text[i + 2:i + 3] == ">" else 2
            else:
                end_cmd()
                i += 1
        elif c == ">":
            if word is not None and "".join(word).isdigit():
                word = None                              # the 2 of 2>
            end_word()
            i += 1
            if text[i:i + 1] in (">", "|"):
                i += 1
            if text[i:i + 1] == "&":                     # >&2: no file
                mode = "drop"
                i += 1
            else:
                mode = "redir"
        elif c == "<":
            if word is not None and "".join(word).isdigit():
                word = None
            end_word()
            if text[i:i + 3] == "<<<":
                mode, i = "drop", i + 3
            elif text[i:i + 2] == "<<":
                mode, i = "heredoc", i + 2
                if text[i:i + 1] == "-":
                    i += 1
            else:
                mode, i = "drop", i + 1
        elif c in "()":
            end_cmd()
            i += 1
        elif c == "#" and word is None:
            j = text.find("\n", i)
            i = n if j < 0 else j
        else:
            add(c)
            i += 1
    end_cmd()
    return cmds


def _strip(ws):
    """ws without what stands in front of the command itself; and whether sudo was there."""
    sudo = False
    for _ in range(8):
        before = len(ws)
        while ws and (re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", ws[0]) or base(ws[0]) in WRAPPERS
                      or ws[0] in KEYWORDS):
            sudo = sudo or base(ws[0]) == "sudo"
            ws = ws[1:]
            while sudo and ws and ws[0].startswith("-"):
                ws = ws[1:]
        if ws and base(ws[0]) == "timeout":
            ws = ws[1:]
            while ws and ws[0].startswith("-"):
                ws = ws[2:] if ws[0] in ("-s", "-k") else ws[1:]
            ws = ws[1:]
        elif ws and base(ws[0]) == "xargs":
            ws = ws[1:]
            while ws and ws[0].startswith("-"):
                ws = ws[2:] if ws[0] in ("-I", "-n", "-P", "-L", "-d", "-E", "-s") else ws[1:]
        if len(ws) == before:
            break
    return ws, sudo


def commands(text, remote=False, depth=0):
    """Every simple command a piece of shell text runs, with what is handed to ssh, `sh -c`, eval and
    a shell's here-document opened up: dicts with `ws` (the words, starting at the command),
    `redirs`, `remote` (it runs on the far side of an ssh), `sudo`, and `cwd` (the folder of a `cd`
    before it at the same level, or None)."""
    out, cwd = [], None
    for c in shell_split(text):
        ws, sudo = _strip(c["ws"])
        rec = {"ws": ws, "redirs": c["redirs"], "remote": remote, "sudo": sudo, "cwd": cwd}
        name = base(ws[0]) if ws else ""
        inner, inner_remote = None, remote
        if depth < 5 and name == "ssh":
            i = 1
            while i < len(ws) and ws[i].startswith("-"):
                i += 2 if (len(ws[i]) == 2 and ws[i][1] in SSH_VALUE_OPTS) else 1
            rest = ws[i + 1:]
            inner, inner_remote = " ".join(rest), True
            if c["heredoc"] is not None and (not rest or base(rest[0]) in SHELLS):
                inner += "\n" + c["heredoc"]
        elif depth < 5 and name in SHELLS:
            if "-c" in ws[1:]:
                inner = " ".join(ws[ws.index("-c") + 1:ws.index("-c") + 2])
            elif c["heredoc"] is not None and not [w for w in ws[1:] if not w.startswith("-")]:
                inner = c["heredoc"]
        elif depth < 5 and name == "eval":
            inner = " ".join(ws[1:])
        if name == "cd":
            cwd = ws[1] if len(ws) > 1 else None
        out.append(rec)
        if inner:
            out.extend(commands(inner, inner_remote, depth + 1))
    return out


def _unhost(t):
    """(path, True) for scp's host:/path, else (t, False)."""
    m = re.match(r"[^\s/:]+:(?=/)", t)
    return (t[m.end():], True) if m else (t, False)


def iter_targets(cmd):
    """Every path a command writes: (command record, path, creates). `creates` is False for what
    only removes or changes a file that is there (rm, chmod, sed -i). A path after `cd DIR` is
    joined to DIR, and a `host:` in front of a path (scp) is taken off."""
    for rec in commands(cmd):
        ws = rec["ws"]
        found = [(t, True) for t in rec["redirs"]]
        if ws:
            b = base(ws[0])
            args = ws[1:]
            rest = [x for x in args if not x.startswith("-")]
            if b in ("sed", "perl") and any(re.match(r"-[A-Za-z]*i|--in-place", a) for a in args):
                found += [(w, False) for w in rest if w.startswith(("/", ".", "~", "$")) or re.match(r"[^\s/:]+:/", w)]
            elif b == "find" and re.search(r"\s-delete\b|\s-exec\s+(?:\S*/)?(?:rm|mv|cp|sed)\b", " " + " ".join(args)):
                found += [(x, False) for x in rest if x.startswith("/")]
            elif b in COPY_WORDS:
                found += [(x, True) for x in rest[-1:]]
            elif b == "mv":
                found += [(x, False) for x in rest[:-1]] + [(x, True) for x in rest[-1:]]
            elif b == "dd":
                found += [(x[3:], True) for x in rest if x.startswith("of=")]
            elif b == "tar":
                if any(re.match(r"-?[a-zA-Z]*x", a) for a in args[:1]) or "--extract" in args:
                    found += [(x, True) for x in rest]
            elif b in ALL_WRITE_WORDS:
                found += [(x, b in CREATE_WORDS) for x in rest]
        for t, creates in found:
            t, host = _unhost(t.strip(",;"))
            if rec["cwd"] and t and not t.startswith(("/", "~", "$")):
                t = rec["cwd"].rstrip("/") + "/" + t
            yield dict(rec, remote=rec["remote"] or host), t, creates


def initd_bad_name(cmd):
    """True when a command would leave a file in the camera's /etc/init.d under a name the boot
    script cannot take: anything but letters, digits and underscore."""
    for rec, t, creates in iter_targets(cmd):
        m = re.match(r"/etc/init\.d(?:/(.*))?$", t)
        if not m:
            continue
        name = (m.group(1) or "").rstrip("/")
        ws = rec["ws"]
        b = base(ws[0]) if ws else ""
        if b == "patch" or (b in ("sed", "perl") and any(re.match(r"-[A-Za-z]*i.|--in-place=", a) for a in ws[1:])):
            return True     # an edit that leaves a backup beside the file
        if not creates:
            continue        # removing a stray file is the cure, not the fault
        if not name:
            if b in COPY_WORDS or b == "mv":
                # copied into the folder: it keeps its own name there
                srcs = [x for x in ws[1:] if not x.startswith("-")][:-1]
                if not srcs or any(not PLAIN_NAME.fullmatch(base(_unhost(x)[0].rstrip("/"))) for x in srcs):
                    return True
            continue
        if not PLAIN_NAME.fullmatch(name):
            return True
    return False


WIFI_PATH = re.compile(r"/etc/(?:network(?:/|$)|hostapd|wpa_supplicant|dhcpd|dnsmasq|udhcpd_wlan)"
                       r"|/lib(?:64)?/firmware/wlan(?:/|$)")
BOOT_PATH = re.compile(r"/(?:etc|lib|lib64|sbin|bin|usr|boot|system|firmware|dsp|bt_firmware)(?:/|$)"
                       r"|/root/(?:scripts|binaries)(?:/|$)|/sys/kernel/config/usb_gadget|/proc/sysrq-trigger$")
POWER_PATH = re.compile(r"/sys/(?:class/power_supply|power(?:/|$)|kernel/debug/(?:regmap|pmic-votable|regulator)"
                        r"|module/msm_poweroff|devices/system/cpu|class/regulator|class/thermal)")
POWER_NAME = re.compile(r"[a]lice_flat_charge|[a]lice_icl_cap|power_supply|pmic-votable|qpnp-smb5")
WIFI_SYS = re.compile(r"/sys/.*(?:icnss|cnss|wlan|rfkill)")

WIFI_PROCS = r"(?:hostapd|wpa_supplicant|cnss_daemon|dhcpd|dnsmasq)"
BOOT_PROCS = r"(?:dropbear|uvc_gadget|udhcpd)"
POWER_PROCS = r"(?:battery_server|sleep_server|power_button_server)"
KILL = r"(?:kill|pkill|killall|start-stop-daemon|stop\.sh|launch\.sh)"

IW_READS = {"info", "link", "dump", "get", "channels", "list", "help", "features", "commands", "event"}
CLI_READS = {"status", "list_sta", "all_sta", "sta", "get_config", "ping", "mib", "help", "interface",
             "get", "list_networks", "scan_results", "signal_poll", "driver_flags", "pmksa", "bss", "ifname"}


def path_area(t):
    if t.startswith("/usr/local"):
        return None
    if WIFI_PATH.match(t) or WIFI_SYS.match(t):
        return "wifi"
    if POWER_PATH.match(t) or POWER_NAME.search(t):
        return "power"
    if BOOT_PATH.match(t):
        return "boot"
    return None


def command_area(ws):
    """The area a command belongs to by what it runs (ws from cmd_words), or None."""
    if not ws:
        return None
    name, args = base(ws[0]), ws[1:]
    plain = [a for a in args if not a.startswith("-")]
    text = " ".join(args)
    if name in ("reboot", "poweroff", "halt", "shutdown") or (name == "init" and plain[:1] in (["0"], ["6"])):
        return "restart"
    if name in ("ifup", "ifdown"):
        return "boot" if re.search(r"\b(?:ecm|usb|rndis|ncm)\d*\b", text) else "wifi"
    if name == "ifconfig" and len(plain) >= 2:
        return "wifi" if plain[0].startswith("wlan") else "boot"
    if name == "ip" and re.search(r"\b(?:add|del|delete|flush|set|change|replace)\b", text):
        return "wifi" if re.search(r"\bwlan", text) else "boot"
    if name == "iw":
        if any(a in ("set", "del", "add", "connect", "disconnect", "offchannel", "cac", "switch", "start",
                     "stop", "leave", "join", "trigger", "wowlan", "roc", "vendor", "reload") for a in plain):
            return "wifi"
        if "scan" in plain and "dump" not in plain:
            return "wifi"
        return None
    if name in ("hostapd_cli", "wpa_cli"):
        verbs, skip = [], False
        for a in args:
            if skip:
                skip = False
            elif a in ("-i", "-p", "-s", "-g", "-a", "-P"):
                skip = True
            elif not a.startswith("-"):
                verbs.append(a)
        return "wifi" if verbs and verbs[0].lower() not in CLI_READS else None
    if name == "iwpriv" and len(plain) >= 2 and not plain[1].lower().startswith("get"):
        return "wifi"
    if name == "rfkill" and plain[:1] and plain[0] in ("block", "unblock", "toggle"):
        return "wifi"
    if name in ("hostapd", "wpa_supplicant", "cnss_daemon", "dhcpd", "dnsmasq"):
        return "wifi"
    if name in ("insmod", "rmmod", "modprobe"):
        if re.search(r"wlan|cnss", text):
            return "wifi"
        if re.search(r"max1726|max77816|smb5|qpnp|qg[-_]", text):
            return "power"
        return None
    if name == "i2cset" or (name == "i2ctransfer" and any(re.match(r"w\d", a) for a in plain)):
        return "power"
    if name == "devmem" and len(plain) >= 3:
        return "power"
    if name in ("passwd", "chpasswd", "usbgadget") or (name == "crontab" and "-l" not in args):
        return "boot"
    script = ws[0] if ws[0].startswith("/etc/init.d/") else \
        plain[0] if name in SHELLS | {"source", "."} and plain[:1] and plain[0].startswith("/etc/init.d/") else ""
    if script and re.search(r"\b(?:start|stop|restart|reload|autostart|autostop)\b", text):
        return "wifi" if base(script) in ("network", "\x61lice_wifi", "\x61lice_wlan") else "boot"
    return None


def system_areas(cmd):
    """The system areas a command reaches into: a set of "boot", "wifi", "power", "restart"."""
    found = set()
    for rec, t, _ in iter_targets(cmd):
        a = path_area(t)
        if a == "boot" and rec["sudo"] and not rec["remote"]:
            continue                                  # this computer's own system files: the sudo question
        if a:
            found.add(a)
    for rec in commands(cmd):
        ws = rec["ws"]
        if not ws:
            continue
        name, text = base(ws[0]), " ".join(ws[1:])
        if name in ("cam", "camctl"):
            # the camera's own request channel: standby policy, the sleep service, a restart
            req = ws[2:] if name == "cam" and ws[1:2] == ["raw"] else ws[1:] if name == "camctl" else []
            if "suspend-tier" in req or req[:1] == ["sleep"]:
                found.add("power")
            if req[1:2] in (["reboot"], ["poweroff"]):
                found.add("restart")
            continue                                  # scripts/cam reboot, boot-check ...: the tool's own
        a = command_area(ws)
        if a:
            found.add(a)
        if re.fullmatch(KILL, name):
            if re.search(r"\b" + WIFI_PROCS + r"\b", text):
                found.add("wifi")
            if re.search(r"\b" + BOOT_PROCS + r"\b", text):
                found.add("boot")
            if re.search(r"\b" + POWER_PROCS + r"\b", text):
                found.add("power")
    return found


def cam_request(cmd):
    """(kind, area, alone) when the command asks scripts/cam for something the user must allow:
    kind "system-change" with its area, or "anyway" (a restart although the check found something).
    `alone` says whether it is the only thing on the line. Else None."""
    recs = commands(cmd)
    for rec in recs:
        ws = rec["ws"]
        if not ws or base(ws[0]) != "cam" or len(ws) < 2:
            continue
        if ws[1] == "system-change" and len(ws) > 2 and ws[2] in AREAS:
            return "system-change", ws[2], len(recs) == 1 and not rec["redirs"]
        if ws[1] == "reboot" and "--anyway" in ws[2:]:
            return "anyway", None, len(recs) == 1 and not rec["redirs"]
    return None


def grant_dir(project):
    return os.path.join(project, "out", ".system-change")


def granted(area, project, session):
    """True when the user allowed this area in this session (scripts/cam system-change wrote it)."""
    try:
        with open(os.path.join(grant_dir(project), area)) as f:
            g = json.load(f)
    except (OSError, ValueError):
        return False
    if session and g.get("session"):
        return g["session"] == session
    return time.time() - float(g.get("at") or 0) < 8 * 3600      # no session to go by: eight hours


def note_pending(kind, area, project, session):
    """Leave word for scripts/cam that the user is being asked: it acts only when it finds this."""
    try:
        d = grant_dir(project)
        os.makedirs(d, exist_ok=True)
        tmp = os.path.join(d, ".pending.%d" % os.getpid())
        with open(tmp, "w") as f:
            json.dump({"kind": kind, "area": area, "session": session or "", "at": time.time()}, f)
        os.replace(tmp, os.path.join(d, "pending"))
    except OSError:
        pass


def check(cmd):
    """Returns the key of the rule a command breaks, or None."""
    parts = [p for p in SEP.split(cmd) if p.strip()]

    # 1. stacking_server
    for p in parts + [c for c in COARSE.split(cmd) if c.strip()]:
        if "stacking_server" not in p and "stacking-server" not in p:
            continue
        if re.search(r"\b(?:kill|pkill|killall|stop|restart|start-stop-daemon|deploy\.sh)\b", p) \
                or re.search(r"\bsystemctl\b|\bservice\b", p):
            return "stacking"
        if re.search(r"/etc/init\.d/\S*stack\S*\s+(?:stop|restart|reload)", p):
            return "stacking"
    if re.search(r"/etc/init\.d/\S*stack\S*\s+(?:stop|restart|reload)", cmd):
        return "stacking"

    # 2. /mnt/persist; a badly named new file in /etc/init.d; the record of what the user allowed
    for p in parts:
        if writes_to(p, r"/mnt/persist"):
            return "persist"
    if initd_bad_name(cmd):
        return "initd_name"
    if any(".system-change" in t for _, t, _ in iter_targets(cmd)):
        return "grant"

    # 3. flashing
    for p in parts:
        if re.search(r"\brauc\b", p) and (not re.search(r"\brauc\s+(?:status|info)\b", p)
                                            or re.search(r"mark|install|write-slot", p)):
            return "flash"
        if re.search(r"\bfastboot\b", p) and not re.search(r"\bfastboot\s+(?:devices|getvar)\b", p):
            return "flash"
        if re.search(r"\babctl\b", p) and re.search(r"--?set|\bset_|mark", p):
            return "flash"
        if re.search(r"\bdd\b", p) and re.search(r"\bof=/dev/", p):
            return "flash"
        if re.search(r"\b(?:flash_erase|flashcp|nandwrite|ubiformat|ubiupdatevol|mtd_debug|qdl|edl|"
                     r"mkfs(?:\.\w+)?|swupdate|sysupgrade)\b", p):
            return "flash"
        if re.search(r">\s*/dev/(?:mmcblk|sd[a-z]|mtd|block/)", p):
            return "flash"

    # 4. wildcard / recursive deletes in the gallery or media folders
    media = r"(?:DCIM|/media\b|/media/|internal_storage|/Volumes/Caira|100CAIRA)"
    for p in parts:
        if not re.search(media, p):
            continue
        is_rm = re.search(RM, p)
        is_find_del = re.search(r"\bfind\b", p) and re.search(r"-delete\b|-exec\s+rm\b", p)
        is_rm_media = re.search(r"\brm-media\b", p)
        if is_find_del:
            return "gallery"
        if is_rm or is_rm_media:
            glob = re.search(r"[*?\[]", p)
            recursive = re.search(r"\s-[a-zA-Z]*[rR]|--recursive", p)
            if glob or recursive:
                return "gallery"
    # `cd <media folder> && rm *` : the rm part names no folder of its own
    if re.search(r"\bcd\s+['\"]?\S*" + media, cmd):
        for p in parts:
            if re.search(RM, p) and (re.search(r"[*?\[]", p) or re.search(r"\s-[a-zA-Z]*[rR]", p)):
                return "gallery"
    # rm-media with a glob anywhere
    if re.search(r"\brm-media\b[^;|&\n]*[*?\[]", cmd):
        return "gallery"
    return None


ASK_MSG = {
    "push": "This publishes commits from this computer (git push). Allow it only if you asked for it.",
    "sudo": "This runs a command as administrator (sudo). Building and testing a feature does not need it.",
    "rm_outside": "This deletes a folder outside the project folder, with everything in it.",
}
# folders a session may clear without a question: its own temporary files and the build caches the scripts make
SAFE_RM = re.compile(r"^(?:/tmp/|/private/tmp/|/var/folders/|/private/var/folders/|"
                     r"(?:~|\$HOME|\$\{HOME\}|/Users/[^/]+|/home/[^/]+)/(?:caira-build|\.cache/caira[^/]*)(?:/|$))")


def check_ask(cmd, project):
    """Returns the key of a question to put to the user before this command runs, or None."""
    for p in [x for x in SEP.split(cmd) if x.strip()]:
        ws = words(p)
        if not ws:
            continue
        # the command word: after any VAR=value assignments and plain wrappers
        while ws and (re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", ws[0]) or ws[0] in ("command", "time", "nohup", "exec")):
            ws = ws[1:]
        if not ws:
            continue
        name = ws[0].rsplit("/", 1)[-1]
        if name == "sudo":
            return "sudo"
        if name == "git":
            raw, i = ws[1:], 0
            while i < len(raw):                      # skip options, and the value of -C DIR / -c key=value
                if raw[i] in ("-C", "-c", "--git-dir", "--work-tree"):
                    i += 2
                elif raw[i].startswith("-"):
                    i += 1
                else:
                    break
            if i < len(raw) and raw[i] == "push":
                return "push"
        if re.search(RM, " " + p) and re.search(r"\s-[a-zA-Z]*[rR]|--recursive", p):
            for w in ws[1:]:
                if w.startswith("-"):
                    continue
                outside = False
                if w.startswith(("~", "$HOME", "${HOME}")) or w in ("/", ".."):
                    outside = True
                elif w.startswith("/"):
                    outside = not (project and (w == project or w.startswith(project.rstrip("/") + "/")))
                elif w.startswith("../") or "/../" in w:
                    outside = True
                if outside and not SAFE_RM.search(w):
                    return "rm_outside"
    return None


def decide(data):
    """(exit status, message for stderr, JSON for stdout or None) for one tool call."""
    tool = data.get("tool_name")
    project = os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or ""
    session = data.get("session_id") or ""
    inp = data.get("tool_input") or {}
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        path = str(inp.get("file_path") or inp.get("notebook_path") or "")
        return (2, MSG["grant"], None) if ".system-change" in path else (0, "", None)
    if tool not in (None, "Bash"):
        return 0, "", None
    cmd = inp.get("command") or ""
    # A name written with its first letter as a one-letter class (/etc/init.d/[a]bc) is that name:
    # the camera's shell expands it, so the rules read it expanded too.
    cmd = re.sub(r"\[([A-Za-z])\](?=[A-Za-z0-9_.])", r"\1", cmd)
    rule = check(cmd)
    if rule:
        return 2, MSG[rule], None

    def out(decision=None, reason=None, context=None):
        o = {"hookEventName": "PreToolUse"}
        if decision:
            o["permissionDecision"], o["permissionDecisionReason"] = decision, reason
        if context:
            o["additionalContext"] = context
        return {"hookSpecificOutput": o}

    req = cam_request(cmd)
    if not req and re.search(r"\bsystem-change\s+['\"]?(?:boot|wifi|power)\b|\bcam\b.*\breboot\b.*--anyway", cmd):
        return 2, STEER["alone"], None
    if req:
        kind, area, alone = req
        if not alone:
            return 2, STEER["alone"], None
        if os.environ.get("CODEX_THREAD_ID"):
            return 2, STEER["by_user"], None        # no question to the user is known to exist there
        note_pending(kind, area, project, session)
        return 0, "", out("ask", SYSTEM_ASK[area if kind == "system-change" else "anyway"])
    areas = system_areas(cmd)
    if "restart" in areas:
        return 2, STEER["restart"], None
    for a in AREAS:
        if a in areas and not granted(a, project, session):
            return 2, STEER[a], None
    context = REMIND % " and ".join(a for a in AREAS if a in areas) if areas else None
    ask = check_ask(cmd, project)
    if ask:
        return 0, "", out("ask", ASK_MSG[ask], context)
    return 0, "", (out(context=context) if context else None)


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(data, dict):
        return 0
    rc, err, js = decide(data)
    if err:
        print(err, file=sys.stderr)
    if js:
        json.dump(js, sys.stdout)
    return rc


if __name__ == "__main__":
    sys.exit(main())
