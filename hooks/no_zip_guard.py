"""PreToolUse hook: refuse shell commands that archive a PCF workspace.

Everything inside the skill can only *detect* a zip after it exists. This
hook is the one check that stops one being made: Claude Code passes it
each Bash/PowerShell command before the command runs, and it answers with
a permission decision.

The rule it enforces is the skill's: **zips are transport, never a
deliverable**. The deliverable is the workspace folder tree -- project.json,
wiki.md, source/, working/, drawings/ -- written in place. An archive of
that tree is at best a redundant copy and at worst the only thing the user
receives, with the real outputs never written.

It is deliberately narrow, because it runs on every command in every
session:

  * only archive CREATION is denied (Compress-Archive, zip, 7z a, tar -c,
    shutil.make_archive, ZipFile(..., "w"), CreateFromDirectory).
    Extraction -- Expand-Archive, unzip, tar -x, unpack_workspace.py --
    is the fix for a stray zip, so it is always allowed.
  * only when the command is about PCF work: it names a .pcf file or a
    pcf2isometric workspace, or it runs from inside one. Zipping holiday
    photos is none of this hook's business.
  * the skill's own build (package.py -> pcf2isometric.skill) is exempt.
    A .skill file IS a zip by definition; that is packaging, not delivery.

Wire it up in settings.json:

    "hooks": {
      "PreToolUse": [
        {"matcher": "Bash|PowerShell",
         "hooks": [{"type": "command",
                    "command": "python \"<skill>/hooks/no_zip_guard.py\""}]}
      ]
    }

Input arrives as JSON on stdin (tool_name, tool_input.command, cwd) and
the decision goes out as JSON on stdout. Any internal failure exits 0
silently: a broken guard must never wedge the user's shell.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# Start of a command segment: line start, a pipe/chain operator, or a
# PowerShell call operator. Anchoring here is what keeps `rm stray.zip`
# -- the correct fix for a stray archive -- from reading as an archive
# command just because the word "zip" appears in a filename.
_CMD_START = r"(?:^|[|;&]+\s*|\bsudo\s+|\bwsl\s+)"

# Commands that CREATE an archive. Extraction is absent on purpose.
CREATE_PATTERNS = (
    r"compress-archive",
    r"\[system\.io\.compression\.zipfile\]\s*::\s*createfromdirectory",
    _CMD_START + r"zip\s",           # `zip -r out.zip dir` (not unzip/gzip)
    _CMD_START + r"7z[a-z]*\s+a\s",  # 7z a / 7za a
    _CMD_START + r"tar\s+[^|;&]*?(?:--create|-{0,2}[a-z]*c[a-z]*\b)",
    r"shutil\.make_archive",
    r"zipfile\.zipfile\s*\([^)]*[\"'][wa]",
    r"tarfile\.open\s*\([^)]*[\"'][wa]",
)

# Even a matching command is allowed when it is one of these.
ALLOW_PATTERNS = (
    r"unpack_workspace\.py",
    r"\bpackage\.py\b",              # the skill's own .skill build
    r"\.skill\b",
    r"expand-archive",
    r"\bunzip\b",
    r"\btar\s+[^|;&]*?(?:--extract|-{0,2}[a-z]*x[a-z]*\b)",
)

# A folder is a pcf2isometric workspace if its project.json carries the
# skill's settings, or if it has the three-folder layout.
CONFIG_MARKERS = {"north_axis", "quadrant", "src_dir", "split_mode",
                  "spool_key", "balloon_spread", "not_to_scale"}
LAYOUT_DIRS = ("source", "working", "drawings")

DENY_REASON = (
    "Blocked by the pcf2isometric no-zip guard: this command would create "
    "an archive of PCF work, and zips are transport, never a deliverable.\n"
    "The deliverable is the workspace folder tree (project.json, wiki.md, "
    "source/, working/, drawings/) written in place. Give the user that "
    "folder path -- do not zip it, and do not offer a zip 'for "
    "convenience'.\n"
    "If a zip genuinely is the only delivery channel (a sandbox with no "
    "filesystem access), say so to the user and let them approve it "
    "explicitly; the receiving side must then run "
    "scripts/unpack_workspace.py <zip> --delete-zip."
)


def _is_workspace(path: Path) -> bool:
    config = path / "project.json"
    if config.is_file():
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
        except Exception:
            data = None
        if isinstance(data, dict) and CONFIG_MARKERS & set(data):
            return True
    return all((path / sub).is_dir() for sub in LAYOUT_DIRS)


def _in_workspace(path: Path) -> bool:
    """True if path is, or sits inside, a pcf2isometric workspace."""
    try:
        path = path.resolve()
    except Exception:
        return False
    for candidate in (path, *path.parents):
        try:
            if _is_workspace(candidate):
                return True
        except OSError:
            continue
    return False


_TOKEN_SPLIT = re.compile(r"[\s\"'`,;()\[\]{}]+")


def _candidate_paths(command: str) -> list[Path]:
    """Path-ish tokens from a command line.

    Two passes, because neither alone is enough: whole quoted strings keep
    paths that contain spaces intact, and splitting on quotes as well digs
    a path out of something like ``python -c "...ZipFile('C:/job/o.zip')"``
    where the whole program is one quoted token.
    """
    tokens: set[str] = set()
    for quoted in re.findall(r"\"([^\"]+)\"|'([^']+)'", command):
        tokens.update(t for t in quoted if t)
    tokens.update(_TOKEN_SPLIT.split(command))
    out: list[Path] = []
    for token in sorted(tokens):
        token = token.strip()
        if not token or token.startswith("-"):
            continue
        if "/" in token or "\\" in token or token.lower().endswith(".pcf"):
            out.append(Path(token))
    return out


def is_pcf_related(command: str, cwd: str | None) -> bool:
    lowered = command.lower()
    if ".pcf" in lowered or "pcf2isometric" in lowered:
        return True
    if cwd and _in_workspace(Path(cwd)):
        return True
    for path in _candidate_paths(command):
        # An output path need not exist yet -- test its parent too.
        for probe in (path, path.parent):
            if _in_workspace(probe):
                return True
    return False


def decide(command: str, cwd: str | None) -> str | None:
    """The deny reason, or None to stay out of the way."""
    if not command:
        return None
    lowered = command.lower()
    if any(re.search(p, lowered) for p in ALLOW_PATTERNS):
        return None
    if not any(re.search(p, lowered) for p in CREATE_PATTERNS):
        return None
    if not is_pcf_related(command, cwd):
        return None
    return DENY_REASON


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    tool_input = payload.get("tool_input") or {}
    command = tool_input.get("command") or ""
    reason = decide(command, payload.get("cwd"))
    if reason is None:
        return 0
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        # A guard that crashes must not block the session.
        raise SystemExit(0)
