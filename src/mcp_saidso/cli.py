from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__, hook, report
from .check import CONTRADICTED, NO_RECORD, PARTLY, check
from .readers import LogError, parse, read, _rows


def _claude_root() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def _codex_root() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"


def recent(limit: Optional[int], app: str = "all") -> List[Path]:
    """Saved sessions on this computer, newest first."""
    found: List[Path] = []
    if app in ("all", "claude-code") and _claude_root().is_dir():
        found += [p for p in _claude_root().glob("*/*.jsonl") if not p.name.startswith("agent-")]
    if app in ("all", "codex") and _codex_root().is_dir():
        found += list(_codex_root().rglob("rollout-*.jsonl"))
    if app in ("all", "gemini"):
        root = Path(os.environ.get("GEMINI_CLI_HOME") or Path.home()) / ".gemini" / "tmp"
        found.extend(p for p in root.glob("*/chats/session-*")
                     if p.suffix in (".json", ".jsonl") and p.is_file())
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found if limit is None else found[:limit]


def _expand(paths: List[str]) -> List[Path]:
    out: List[Path] = []
    for raw in paths:
        p = Path(raw).expanduser()
        if p.is_dir():
            out += sorted(q for q in p.rglob("*") if q.suffix in (".json", ".jsonl") and q.is_file())
        else:
            out.append(p)
    return out


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="mcp-saidso",
        description="Check what an AI agent says it did against what its tools really returned.",
        epilog='Run "mcp-saidso hook" as a Claude Code Stop hook. Everything runs on this computer: no network, no AI model.',
    )
    ap.add_argument("logs", nargs="*", help='session logs or folders of them; "-" reads one from standard input')
    ap.add_argument("--last", type=int, metavar="N", help="check the N newest Claude Code, Codex and Gemini CLI sessions on this computer")
    ap.add_argument("--app", choices=("all", "claude-code", "codex", "gemini"), default="all", help="which app's sessions --last looks at")
    ap.add_argument("--calls", action="store_true", help="list every tool call and whether it really worked")
    ap.add_argument("--all", action="store_true", dest="show_all", help="also show the claims that hold up and the unclear ones")
    ap.add_argument("--format", choices=("text", "json", "markdown"), default="text")
    ap.add_argument("--ignore", action="append", choices=(CONTRADICTED, PARTLY, NO_RECORD), default=[], help="leave out one kind of finding (can be repeated)")
    ap.add_argument("--no-fail", action="store_true", help="exit 0 even when a claim is wrong")
    ap.add_argument("--version", action="version", version=f"mcp-saidso {__version__}")
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if argv[:1] == ["hook"]:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        out = hook.main(sys.stdin.read())
        if out:
            print(out)
        return 0

    ap = build_parser()
    args = ap.parse_args(argv)
    if args.last is not None and args.last < 1:
        ap.error("--last needs a number from 1 up")
    if not args.logs and args.last is None:
        ap.print_help()
        return 2

    results, failed = [], 0
    several = False
    if args.logs == ["-"]:
        try:
            if hasattr(sys.stdin, "reconfigure"):
                sys.stdin.reconfigure(encoding="utf-8", errors="replace")
            sessions = [parse(_rows(sys.stdin.read(), "standard input"), "standard input")]
        except LogError as exc:
            print(f"mcp-saidso: {exc}", file=sys.stderr)
            return 2
    else:
        paths = _expand(args.logs) + (recent(args.last, args.app) if args.last else [])
        if not paths:
            print("mcp-saidso: no session logs found", file=sys.stderr)
            return 2
        several = len(paths) > 1
        sessions = []
        for p in paths:
            try:
                sessions.append(read(p))
            except LogError as exc:
                failed += 1
                print(f"mcp-saidso: skipped {exc}", file=sys.stderr)
        if not sessions:
            return 2
    for s in sessions:
        results.append((s, [f for f in check(s) if f.verdict not in args.ignore]))

    if args.calls:
        print(report.calls(results))
    elif args.format == "json":
        print(report.as_json(results, args.show_all))
    elif args.format == "markdown":
        print(report.markdown(results, args.show_all))
    else:
        print(report.text(results, args.show_all, only_files_with_findings=several))
    if failed and not args.calls:
        print(f"mcp-saidso: {failed} file(s) skipped", file=sys.stderr)
    wrong = any(f.problem for _, fs in results for f in fs)
    return 1 if wrong and not args.no_fail and not args.calls else 0
