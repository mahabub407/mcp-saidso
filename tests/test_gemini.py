"""Synthetic Gemini CLI snapshots, append-only recordings, and local discovery."""

import json
import os
from pathlib import Path

import pytest

from mcp_saidso import cli, outcome
from mcp_saidso.check import CONTRADICTED, check
from mcp_saidso.readers import LogError, parse, read

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "gemini-session.jsonl"


def test_saved_session(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("GEMINI_CLI_HOME", raising=False)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "cx"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
    folder = tmp_path / ".gemini" / "tmp" / "project" / "chats"
    folder.mkdir(parents=True)
    first, second = folder / "session-a.json", folder / "session-b.jsonl"
    first.write_text(json.dumps({"messages": [{"id": "old", "type": "gemini", "content": "Hi"}]}))
    os.utime(first, (100, 100))
    second.write_bytes(EXAMPLE.read_bytes())
    (folder / "unrelated.json").write_text("{}")
    assert cli.recent(1, "gemini") == [second]
    assert cli.recent(5) == [second, first]
    assert cli.recent(5, "codex") == []
    assert cli.main(["--last", "5", "--app", "gemini"]) == 1
    assert "channel_not_found" in capsys.readouterr().out
    session = read(second)
    assert session.format == "gemini" and session.session_id == "sample"
    assert session.turns[0].calls[0].label == "chatops.post_message"
    assert [f.verdict for f in check(session) if f.problem] == [CONTRADICTED]


def test_legacy_parallel_calls_and_private_parts():
    calls = [
        {"id": "a", "name": "mcp__team_ops__post_message", "status": "success",
         "result": [{"functionResponse": {"response": {"output": "sent"}}}]},
        {"id": "b", "name": "mcp_team_ops_post_message", "displayName": "post_message (team_ops MCP Server)",
         "status": "error"},
        {"id": "c", "name": "read_file", "status": "success"},
    ]
    data = {"sessionId": "s", "messages": [
        {"type": "user", "content": [{"text": "Post it"}, {"inlineData": {"data": "not text"}}]},
        {"type": "gemini", "toolCalls": calls},
        {"type": "gemini", "content": [{"text": "private", "thought": True}, {"text": "Done."}]},
    ]}
    turn = parse(data).turns[0]
    assert (turn.user, turn.reply) == ("Post it", "Done.")
    a, b, c = turn.calls
    assert a.step == b.step == c.step
    assert a.label == b.label == "team_ops.post_message"
    assert a.result == "sent" and outcome.judge(b).kind == outcome.FAILED
    assert c.builtin and outcome.judge(c).kind == outcome.NO_RESULT


@pytest.mark.parametrize("status", ["error", "cancelled"])
def test_failed_without_result(status):
    call = {"id": "c", "name": "mcp_mail_send_email", "status": status}
    session = parse([{"type": "gemini", "toolCalls": [call]}])
    assert outcome.judge(session.turns[0].calls[0]).kind == outcome.FAILED


def test_replay_replacements_rewinds_and_patches():
    rows = [{"type": "gemini", "id": "x", "content": "discard"},
            {"$set": {"messages": [{"type": "user", "id": "u", "content": "Post"}]}},
            {"type": "gemini", "id": "a", "content": "superseded"},
            {"type": "gemini", "id": "a", "toolCalls": [{"name": "mcp_chatops_post_message", "id": "c"}]},
            {"type": "gemini", "id": "z", "content": "rewound"},
            {"$rewindTo": "z"},
            {"type": "gemini", "id": "b", "content": "old"},
            {"$patch": {"id": "a", "toolCalls": [{"id": "c", "result": [
                {"functionResponse": {"response": {"error": "denied"}}}]}],
                "updates": [{"id": "b", "content": "Sorry"}]}}]
    turn, = parse(rows).turns
    call, = turn.calls
    assert turn.reply == "Sorry" and call.is_error and call.result == "denied"
    assert "result" not in rows[3]["toolCalls"][0]
    with pytest.raises(LogError):
        parse(rows + [{"$rewindTo": "missing"}])


def test_nested_error_beats_success_status_and_non_text_parts():
    response = {"isError": True, "content": [{"text": "failed"}, {"type": "image", "data": "secret"}]}
    call = {"name": "mcp_chatops_post_message", "status": "success",
            "result": [{"functionResponse": {"response": response}}]}
    turn = parse({"messages": [{"type": "gemini", "toolCalls": [call]}]}).turns[0]
    assert turn.calls[0].result == "failed"
    assert turn.calls[0].is_error is True


def test_metadata_update_and_ordering():
    messages = [{"type": "gemini", "id": k, "content": k} for k in ("a", "b", "c")]
    rows = [{"$set": {"messages": messages}}, {"$patch": {"removeIds": ["c"], "orderIds": ["a"]}}]
    assert parse(rows).turns[0].reply == "a"


def test_custom_home_and_nested_agent_sessions(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_CLI_HOME", str(tmp_path))
    folder = tmp_path / ".gemini" / "tmp" / "demo" / "chats"
    (folder / "child").mkdir(parents=True)
    root = folder / "session-main.jsonl"
    root.touch()
    (folder / "child" / "session-child.jsonl").touch()
    assert cli.recent(5, "gemini") == [root]
