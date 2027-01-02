"""Turn a saved log into turns of calls and replies.

Reads Claude Code, Codex CLI and Gemini CLI sessions and plain messages in the
OpenAI (chat and Responses) and Anthropic shapes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .model import Call, Session, Turn


class LogError(Exception):
    """The file isn't a log this tool can read."""


def _text(content: Any) -> str:
    """Join the text of a message or a tool result."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(t for t in (_text(c) for c in content) if t)
    if isinstance(content, dict):
        if isinstance(content.get("text"), str):
            return content["text"]
        if "content" in content and content.get("type") not in ("image", "resource_link"):
            return _text(content["content"])
        if content.get("type") in ("image", "input_image", "output_image", "audio", "document"):
            return f"[{content['type']}]"
        return json.dumps(content, ensure_ascii=False)
    return str(content)


def _args(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            val = json.loads(raw)
            return val if isinstance(val, dict) else {"value": val}
        except ValueError:
            return {"input": raw}
    return {}


def split_mcp_name(name: str) -> Tuple[str, str]:
    """mcp__github__create_issue -> (github, create_issue)"""
    if name.startswith("mcp__"):
        rest = name[5:]
        if "__" in rest:
            server, tool = rest.split("__", 1)
            return server, tool
    return "", name


_ROUTER = re.compile(r"^(?:mcp_)?(?:execute|call|use|invoke|run)[-_ ]?(?:mcp[-_ ]?)?(?:tool|function)s?$", re.I)


def _unwrap(call: Call) -> None:
    """Gateways and tool routers put the real call inside their own:
    execute_tool(server_name, tool_name, params)."""
    if not _ROUTER.match(call.name):
        return
    inner = next((call.args[k] for k in ("tool_name", "toolName", "tool", "name", "function_name") if isinstance(call.args.get(k), str)), "")
    if not inner:
        return
    server = next((call.args[k] for k in ("server_name", "serverName", "server") if isinstance(call.args.get(k), str)), call.server)
    args = next((call.args[k] for k in ("params", "arguments", "args", "input", "tool_input", "parameters") if k in call.args), {})
    inner_server, name = split_mcp_name(inner)
    call.name, call.server, call.args = name, inner_server or server, _args(args)
    call.builtin = False


class _Builder:
    def __init__(self, source: str, fmt: str) -> None:
        self.session = Session(source=source, format=fmt)
        self.by_id: Dict[str, Call] = {}
        self._step = 0
        self._msg = ""

    def _turn(self) -> Turn:
        if not self.session.turns:
            self.session.turns.append(Turn(index=1))
        return self.session.turns[-1]

    def user(self, text: str) -> None:
        turn = self.session.turns[-1] if self.session.turns else None
        # No answer yet: the user added something while the agent was working.
        if turn is not None and not turn.reply:
            turn.user = f"{turn.user}\n{text}".strip()
            return
        self.session.turns.append(Turn(index=len(self.session.turns) + 1, user=text))

    def say(self, text: str, message_id: str = "") -> None:
        if not text.strip():
            return
        turn = self._turn()
        # A second message with no call in between replaces the first: the agent
        # was sent back (by a Stop hook, say) and corrected itself.
        if message_id and self._msg and message_id != self._msg:
            turn.reply = ""
        self._msg = message_id
        turn.reply = f"{turn.reply}\n\n{text}".strip() if turn.reply else text

    def sent_back(self) -> None:
        """A Stop hook turned the reply down, so what comes next replaces it."""
        self._turn().reply = ""

    def call(self, call: Call) -> None:
        turn = self._turn()
        # Words said before a call are progress, not the final account.
        turn.reply = ""
        _unwrap(call)
        call.step = self._step
        turn.calls.append(call)
        if call.call_id:
            self.by_id[call.call_id] = call

    def batch(self, calls: List[Call]) -> None:
        """Gemini records parallel calls with their results already attached."""
        for call in calls:
            self.call(call)
        if calls:
            self._step += 1

    def result(self, call_id: str, text: str, is_error: Optional[bool]) -> None:
        call = self.by_id.get(call_id)
        if call is None:
            return
        self._step += 1  # an answer came back, so the next call is a new step
        call.result = text
        if is_error is not None:
            call.is_error = is_error


# ---------------------------------------------------------------- Claude Code

_WRAPPED = re.compile(r"^\s*<(?:command-|local-command|system-reminder|task-notification|bash-)", re.I)


def _claude_code(rows: List[dict], source: str) -> Session:
    b = _Builder(source, "claude-code")
    seen_blocks = set()
    for row in rows:
        kind = row.get("type")
        if kind not in ("user", "assistant") or row.get("isSidechain"):
            continue
        if row.get("isMeta"):
            if _text((row.get("message") or {}).get("content")).startswith("Stop hook feedback"):
                b.sent_back()
            continue
        b.session.session_id = b.session.session_id or str(row.get("sessionId") or "")
        msg = row.get("message") or {}
        content = msg.get("content")
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content or ""}]
        if kind == "user":
            said = []
            for bl in blocks:
                if not isinstance(bl, dict):
                    continue
                if bl.get("type") == "tool_result":
                    # Claude Code writes is_error only when it is true.
                    b.result(str(bl.get("tool_use_id")), _text(bl.get("content")), bool(bl.get("is_error")))
                elif bl.get("type") == "text":
                    said.append(bl.get("text") or "")
            text = "\n".join(said).strip()
            if text and not _WRAPPED.match(text) and not text.startswith("[Request interrupted"):
                b.user(text)
            continue
        for i, bl in enumerate(blocks):
            if not isinstance(bl, dict):
                continue
            if bl.get("type") == "text":
                key = (row.get("uuid"), i)
                if key not in seen_blocks:
                    seen_blocks.add(key)
                    b.say(bl.get("text") or "", str(msg.get("id") or ""))
            elif bl.get("type") == "tool_use":
                if str(bl.get("id")) in b.by_id:
                    continue
                server, name = split_mcp_name(str(bl.get("name") or ""))
                b.call(Call(name=name, args=_args(bl.get("input")), server=server, call_id=str(bl.get("id") or ""), builtin=not server))
    return b.session


# ------------------------------------------------------------------ Codex CLI


_CODEX_HEAD = re.compile(r"\A(?:Wall time: [^\n]*\n+)(?:[^\n]{0,80}\n+)?Output:\n?")


def _codex_result(call: Call, res: Any, status: str) -> None:
    """The server's own answer, before Codex adds its header and drops the flag."""
    if isinstance(res, dict) and "Err" in res:
        call.result, call.is_error = _text(res["Err"]), True
        return
    ok = res.get("Ok", res) if isinstance(res, dict) else res
    if isinstance(ok, dict):
        call.result = _text(ok.get("content"))
        if not call.result and ok.get("structuredContent") is not None:
            call.result = _text(ok["structuredContent"])
        call.is_error = bool(ok.get("isError", ok.get("is_error")))
    else:
        call.result, call.is_error = _text(ok), False
    if status == "failed":
        call.is_error = True


def _codex(rows: List[dict], source: str) -> Session:
    b = _Builder(source, "codex")
    payloads = [r["payload"] for r in rows if isinstance(r.get("payload"), dict)]
    typed = any(p.get("type") == "user_message" or (p.get("item") or {}).get("type") == "UserMessage" for p in payloads if isinstance(p.get("item") or {}, dict))
    last_user = ""

    def server_call(cid: str, server: Any, tool: Any, args: Any, res: Any, status: str) -> None:
        call = b.by_id.get(cid)
        if call is None:
            call = Call(name=str(tool or ""), call_id=cid)
            b.call(call)
        call.name, call.server, call.builtin = str(tool or call.name), str(server or call.server), False
        if isinstance(args, dict):
            call.args = args
        b.result(cid, "", None)
        _codex_result(call, res, status)

    for row in rows:
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        kind, ptype = row.get("type"), payload.get("type")
        item = payload.get("item") if ptype == "item_completed" and isinstance(payload.get("item"), dict) else {}
        if kind == "session_meta":
            b.session.session_id = b.session.session_id or str(payload.get("id") or payload.get("session_id") or "")
        elif kind == "event_msg" and (ptype == "user_message" or item.get("type") == "UserMessage"):
            text = _text(item.get("content")) if item else _text(payload.get("message"))
            if text and text != last_user:  # some versions write it both ways
                b.user(text)
            last_user = text
        elif kind == "event_msg" and ptype == "mcp_tool_call_end":
            inv = payload.get("invocation") or {}
            server_call(str(payload.get("call_id") or ""), inv.get("server"), inv.get("tool"), inv.get("arguments"), payload.get("result"), "")
        elif item.get("type") == "McpToolCall":
            res = item.get("result")
            server_call(str(item.get("id") or ""), item.get("server"), item.get("tool"), item.get("arguments"), item.get("error") if res is None else res, str(item.get("status") or ""))
        elif kind == "response_item" and ptype == "message" and payload.get("role") == "user" and not typed:
            text = _text(payload.get("content"))
            if text and not text.lstrip().startswith(("<", "# AGENTS.md")):
                b.user(text)
        elif kind == "response_item" and ptype == "message" and payload.get("role") == "assistant":
            last_user = ""
            b.say(_text(payload.get("content")), str(payload.get("id") or ""))
        elif kind == "response_item" and ptype in ("function_call", "custom_tool_call", "local_shell_call"):
            last_user = ""
            full = str(payload.get("name") or "shell")
            space = str(payload.get("namespace") or "")
            if space.startswith("mcp__") and not full.startswith("mcp__"):
                full = f"{space.rstrip('_')}__{full.lstrip('_')}"
            server, name = split_mcp_name(full)
            cid = str(payload.get("call_id") or payload.get("id") or "")
            if cid in b.by_id:
                continue
            b.call(Call(name=name, server=server, call_id=cid, builtin=not server, args=_args(payload.get("arguments", payload.get("input")))))
        elif kind == "response_item" and ptype in ("function_call_output", "custom_tool_call_output"):
            call = b.by_id.get(str(payload.get("call_id") or ""))
            if call is not None and call.result is None:
                out = payload.get("output")
                text = _text(out.get("content", out) if isinstance(out, dict) else out)
                b.result(call.call_id, _CODEX_HEAD.sub("", text), None)
    return b.session


# ---------------------------------------------------------------- Gemini CLI

def _items(value: Any) -> list:
    return value if isinstance(value, list) else []


def _is_gemini_record(row: dict) -> bool:
    if row.get("type") == "gemini":
        return True
    update = row.get("$set")
    return isinstance(update, dict) and any(
        isinstance(m, dict) and m.get("type") == "gemini" for m in _items(update.get("messages"))
    )


def _gemini_messages(rows: List[dict]) -> List[dict]:
    """Replay the append-only file before judging any superseded attempts."""
    messages: Dict[Any, dict] = {}

    def put(row: dict) -> None:
        key = row.get("id")
        messages[key if isinstance(key, str) else object()] = row.copy()

    for row in rows:
        if isinstance(row.get("$set"), dict):
            snapshot = row["$set"].get("messages")
            if isinstance(snapshot, list):
                messages.clear()
                for msg in snapshot:
                    if isinstance(msg, dict):
                        put(msg)
        elif isinstance(row.get("$rewindTo"), str):
            # The target itself is removed. An unknown target clears the session.
            while messages:
                if messages.popitem()[0] == row["$rewindTo"]:
                    break
        elif isinstance(row.get("$patch"), dict):
            patch = row["$patch"]
            for update in [patch] + _items(patch.get("updates")):
                if not isinstance(update, dict) or not isinstance(update.get("id"), str):
                    continue
                msg = messages.get(update["id"])
                if msg is None:
                    continue
                if "content" in update:
                    msg["content"] = update["content"]
                results = {p["id"]: p["result"] for p in _items(update.get("toolCalls"))
                           if isinstance(p, dict) and isinstance(p.get("id"), str) and "result" in p}
                if results:
                    msg["toolCalls"] = [
                        dict(c, result=results[c["id"]]) if isinstance(c.get("id"), str) and c["id"] in results else c
                        for c in _items(msg.get("toolCalls")) if isinstance(c, dict)
                    ]
            for key in _items(patch.get("removeIds")):
                if isinstance(key, str):
                    messages.pop(key, None)
            for key in _items(patch.get("orderIds")):
                if isinstance(key, str) and key in messages:
                    messages[key] = messages.pop(key)
        elif row.get("type") in ("user", "gemini"):
            put(row)
    return list(messages.values())


def _gemini_text(parts: Any) -> str:
    if isinstance(parts, str):
        return parts
    return "\n".join(p if isinstance(p, str) else p["text"] for p in _items(parts)
                     if isinstance(p, str) or (isinstance(p, dict) and not p.get("thought")
                                               and isinstance(p.get("text"), str)))


def _gemini_call(tool: dict) -> Call:
    name = str(tool.get("name") or "")
    server, short = split_mcp_name(name)
    if not server and name.startswith("mcp_"):
        display = re.fullmatch(r"(.+) \((.+) MCP Server\)", str(tool.get("displayName") or ""))
        if display and name == f"mcp_{display[2]}_{display[1]}":
            server, short = display[2], display[1]
        elif match := re.fullmatch(r"mcp_([^_]+)_(.+)", name):
            server, short = match.groups()
    call = Call(name=short, server=server, call_id=str(tool.get("id") or ""),
                args=_args(tool.get("args")), builtin=not server)
    result = tool.get("result")
    parts = result if isinstance(result, list) else [result]
    failed = tool.get("status") in ("error", "cancelled")
    texts = []
    for part in parts:
        if isinstance(part, dict) and isinstance(part.get("functionResponse"), dict):
            response = part["functionResponse"].get("response")
            if isinstance(response, dict):
                if response.get("isError") in (True, "true"):
                    failed = True
                if response.get("error"):
                    failed = True
                    response = response["error"]
                elif "content" in response:
                    response = _gemini_text(response["content"])
                else:
                    response = response.get("output", response)
            if isinstance(response, list):
                response = _gemini_text(response)
            if response is not None and response != "":
                texts.append(_text(response))
        elif text := _gemini_text([part]):
            texts.append(text)
    if texts:
        call.result = "\n".join(texts)
    if failed:
        call.is_error = True
    elif texts and tool.get("status") == "success":
        call.is_error = False
    return call


def _gemini(rows: List[dict], source: str) -> Session:
    b = _Builder(source, "gemini")
    for row in _gemini_messages(rows):
        text = _gemini_text(row.get("content"))
        if row.get("type") == "user":
            b.user(text)
        elif row.get("type") == "gemini":
            b.say(text, str(row.get("id") or ""))
            calls = [_gemini_call(t) for t in _items(row.get("toolCalls")) if isinstance(t, dict) and t.get("name")]
            b.batch(calls)
    if not b.session.turns:
        raise LogError(f"{source}: no Gemini CLI messages left in the session")
    return b.session


# --------------------------------------------------------------- Message lists


def _messages(rows: Iterable[Any], source: str) -> Session:
    b = _Builder(source, "messages")
    fallback = 0
    last_ids: List[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        role, rtype = row.get("role"), row.get("type")
        # OpenAI Responses items
        if rtype in ("function_call", "mcp_call"):
            cid = str(row.get("call_id") or row.get("id") or "")
            server, name = split_mcp_name(str(row.get("name") or ""))
            call = Call(name=name, server=server or str(row.get("server_label") or ""), call_id=cid, args=_args(row.get("arguments")))
            b.call(call)
            if rtype == "mcp_call":
                err = row.get("error")
                call.result, call.is_error = (_text(err), True) if err else (_text(row.get("output")), False)
            continue
        if rtype == "function_call_output":
            b.result(str(row.get("call_id")), _text(row.get("output")), None)
            continue
        if role in ("system", "developer"):
            continue
        if role in ("tool", "function"):
            cid = str(row.get("tool_call_id") or row.get("id") or "")
            if cid not in last_ids and last_ids:
                same = [c for c in last_ids if c.split("~")[0] == cid]
                if same or cid not in b.by_id:
                    cid = (same or last_ids)[0]
            if cid in last_ids:
                last_ids.remove(cid)
            flag = row.get("is_error", row.get("isError", row.get("error")))
            b.result(cid, _text(row.get("content")), flag if isinstance(flag, bool) else None)
            continue
        content = row.get("content")
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content or ""}]
        if role == "user":
            said = []
            for bl in blocks:
                if isinstance(bl, dict) and bl.get("type") in ("tool_result", "mcp_tool_result"):
                    b.result(str(bl.get("tool_use_id")), _text(bl.get("content")), bl.get("is_error") if isinstance(bl.get("is_error"), bool) else None)
                else:
                    said.append(_text(bl))
            text = "\n".join(s for s in said if s).strip()
            if text:
                b.user(text)
            continue
        if role == "assistant" or rtype == "message":
            for bl in blocks:
                if isinstance(bl, dict) and bl.get("type") in ("tool_use", "mcp_tool_use"):
                    server, name = split_mcp_name(str(bl.get("name") or ""))
                    b.call(Call(name=name, server=server or str(bl.get("server_name") or ""), call_id=str(bl.get("id") or ""), args=_args(bl.get("input"))))
                elif isinstance(bl, dict) and bl.get("type") == "mcp_tool_result":
                    b.result(str(bl.get("tool_use_id")), _text(bl.get("content")), bool(bl.get("is_error")))
                elif isinstance(bl, dict) and bl.get("type") in ("thinking", "redacted_thinking", "reasoning"):
                    continue
                else:
                    b.say(_text(bl))
            last_ids = []
            for tc in row.get("tool_calls") or []:
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
                cid = str(tc.get("id") or "")
                # Some logs reuse or leave out ids, so keep each call apart.
                if not cid or cid in b.by_id:
                    fallback += 1
                    cid = f"{cid or 'call'}~{fallback}"
                server, name = split_mcp_name(str(fn.get("name") or ""))
                b.call(Call(name=name, server=server, call_id=cid, args=_args(fn.get("arguments", fn.get("input")))))
                last_ids.append(cid)
    return b.session


# ---------------------------------------------------------------------- Entry


def _rows(text: str, source: str) -> Any:
    text = text.lstrip("\ufeff")
    try:
        return json.loads(text)
    except ValueError:
        pass
    rows, bad = [], 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            bad += 1  # a session still being written can end in half a line
    if not rows or bad > max(1, len(rows) // 10):
        raise LogError(f"{source}: not JSON or JSON Lines")
    return rows


def _as_messages(data: Any) -> Optional[List[Any]]:
    if isinstance(data, list) and data and all(isinstance(d, dict) for d in data):
        if any(d.get("role") or d.get("type") in ("function_call", "mcp_call") for d in data):
            return data
    if isinstance(data, dict):
        for key in ("messages", "traj", "trajectory", "conversation", "input", "output", "items"):
            if isinstance(data.get(key), list):
                got = _as_messages(data[key])
                if got:
                    return got
    return None


def parse(data: Any, source: str = "log") -> Session:
    rows = data if isinstance(data, list) else [data]
    dicts = [r for r in rows if isinstance(r, dict)]
    if any(r.get("type") in ("response_item", "event_msg", "session_meta") and "payload" in r for r in dicts):
        return _codex(dicts, source)
    if any(r.get("type") in ("user", "assistant") and isinstance(r.get("message"), dict) for r in dicts):
        return _claude_code(dicts, source)
    gemini = dicts
    if isinstance(data, dict) and isinstance(data.get("messages"), list):
        gemini = [m for m in data["messages"] if isinstance(m, dict)]
    if any(_is_gemini_record(r) for r in gemini):
        session = _gemini(gemini, source)
        session.session_id = next((r["sessionId"] for r in dicts if isinstance(r.get("sessionId"), str)), "")
        return session
    msgs = _as_messages(data)
    if msgs:
        session = _messages(msgs, source)
        if isinstance(data, dict):
            for t in data.get("tools") or []:
                fn = t.get("function", t) if isinstance(t, dict) else {}
                if isinstance(fn, dict) and fn.get("name"):
                    session.tools.append(split_mcp_name(str(fn["name"]))[1])
        return session
    raise LogError(f"{source}: no messages found. Expected a Claude Code, Codex or Gemini CLI session, or a list of OpenAI or Anthropic messages")


def read(path: Path) -> Session:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise LogError(f"{path}: {exc.strerror or exc}") from exc
    return parse(_rows(text, str(path)), str(path))
