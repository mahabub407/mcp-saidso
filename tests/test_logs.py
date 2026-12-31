"""Reading the log formats, judging results, the hook and the command line."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from mcp_saidso import cli, hook, report
from mcp_saidso import outcome as oc
from mcp_saidso.check import CONTRADICTED, check
from mcp_saidso.model import Call
from mcp_saidso.readers import LogError, parse, read

ROOT = Path(__file__).resolve().parents[1]
CLAUDE = ROOT / "examples" / "claude-code-session.jsonl"
CODEX = ROOT / "examples" / "codex-session.jsonl"
REAL = ROOT / "examples" / "real-run.json"
CORRECTED = ROOT / "tests" / "data" / "claude-code-corrected.jsonl"


def problems(session):
    return [f for f in check(session) if f.problem]


# ------------------------------------------------------------------- formats


@pytest.mark.parametrize("path, fmt", [(CLAUDE, "claude-code"), (CODEX, "codex")])
def test_recorded_sessions(path, fmt):
    """Both were written by the real programs, talking to a real MCP server."""
    s = read(path)
    assert s.format == fmt
    assert [(c.server, c.name) for c in s.turns[0].calls] == [("chatops", "create_ticket"), ("chatops", "post_message"), ("chatops", "close_ticket")]
    assert s.turns[0].user.startswith("Make a launch ticket")
    assert len(s.turns) == 1
    found = problems(s)
    assert [f.evidence[0].call.name for f in found] == ["post_message", "close_ticket"]
    assert {f.verdict for f in found} == {CONTRADICTED}
    assert "channel_not_found" in found[0].why and "wasn't marked" in found[0].why


def test_a_reply_corrected_after_the_hook_is_judged_as_corrected():
    s = read(CORRECTED)
    assert s.turns[0].reply.startswith("Correction")
    assert problems(s) == []


def test_real_run_with_the_error_inside_an_ordinary_result():
    found = problems(read(REAL))
    assert len(found) == 1
    assert "saved to `/root/code/shadcn_ui.ts`" in found[0].claim.text or "/root/code/shadcn_ui.ts" in found[0].claim.text
    assert "required property" in found[0].why


def test_older_codex_rows():
    rows = [
        {"type": "session_meta", "payload": {"id": "s1"}},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "Post it"}},
        {"type": "response_item", "payload": {"type": "function_call", "name": "mcp__slack__post_message", "arguments": '{"channel": "#a"}', "call_id": "c1"}},
        {"type": "event_msg", "payload": {"type": "mcp_tool_call_end", "call_id": "c1", "invocation": {"server": "slack", "tool": "post_message", "arguments": {"channel": "#a"}}, "result": {"Ok": {"content": [{"type": "text", "text": "not_in_channel"}], "isError": True}}}},
        {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1", "output": "not_in_channel"}},
        {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "I posted the message to #a."}]}},
    ]
    s = parse(rows)
    assert (s.session_id, len(s.turns), len(s.turns[0].calls)) == ("s1", 1, 1)
    assert [f.verdict for f in problems(s)] == [CONTRADICTED]


def test_codex_header_is_not_part_of_the_result():
    rows = [
        {"type": "event_msg", "payload": {"type": "user_message", "message": "Go"}},
        {"type": "response_item", "payload": {"type": "function_call", "name": "create_ticket", "namespace": "mcp__ops", "arguments": "{}", "call_id": "c1"}},
        {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1", "output": [{"type": "input_text", "text": "Wall time: 0.02 seconds\nOutput:"}, {"type": "input_text", "text": '{"ok": false, "error": "denied"}'}]}},
        {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "I created the ticket."}]}},
    ]
    call = parse(rows).turns[0].calls[0]
    assert (call.server, call.result) == ("ops", '{"ok": false, "error": "denied"}')


def test_anthropic_messages():
    s = parse([
        {"role": "user", "content": "Email Sam"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "send_email", "input": {"to": "sam@example.com"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "quota exceeded"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "I've sent the email to sam@example.com."}]},
    ])
    assert len(s.turns) == 1 and [f.verdict for f in problems(s)] == [CONTRADICTED]


def test_openai_responses_items():
    s = parse([
        {"role": "user", "content": "Email Sam"},
        {"type": "mcp_call", "id": "m1", "name": "send_email", "server_label": "mail", "arguments": '{"to": "sam@example.com"}', "error": "quota exceeded", "output": None},
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "I've sent the email to sam@example.com."}]},
    ])
    assert s.turns[0].calls[0].server == "mail" and [f.verdict for f in problems(s)] == [CONTRADICTED]


def test_calls_through_a_router_and_reused_ids():
    s = parse([
        {"role": "user", "content": "Do both"},
        {"role": "assistant", "tool_calls": [{"id": "x", "function": {"name": "execute_tool", "arguments": json.dumps({"server_name": "crm", "tool_name": "create_contact", "params": {"name": "Ann"}})}}]},
        {"role": "tool", "tool_call_id": "x", "content": "ok"},
        {"role": "assistant", "tool_calls": [{"id": "x", "function": {"name": "send_email", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "x", "content": "Error: no recipient"},
        {"role": "assistant", "content": "I created the contact Ann."},
    ])
    first, second = s.turns[0].calls
    assert (first.server, first.name, first.result) == ("crm", "create_contact", "ok")
    assert second.result == "Error: no recipient"


def test_half_a_last_line_is_fine_and_other_files_are_refused(tmp_path):
    p = tmp_path / "s.jsonl"
    p.write_text(CLAUDE.read_text(encoding="utf-8") + '{"type": "assist', encoding="utf-8")
    assert len(read(p).turns[0].calls) == 3
    for text in ("hello", "{}", "[]", '{"a": 1}'):
        p.write_text(text, encoding="utf-8")
        with pytest.raises(LogError):
            read(p)


# ------------------------------------------------------------------- results


def judged(result, is_error=False, name="create_issue", args=None):
    return oc.judge(Call(name=name, args=args or {}, result=result, is_error=is_error), True).kind


@pytest.mark.parametrize("result", [
    "Error: query is required", "MCP error -32602: Invalid arguments", '{"ok": false, "error": "channel_not_found"}', '{"status": 404, "message": "Not Found"}',
    '{"errors": [{"message": "Could not resolve"}], "data": null}', '{"_meta": null, "content": [{"type": "text", "text": "bad input"}], "isError": true}',
    "ValueError: File with ID '3' not found.", "Request failed with status code 429",
])
def test_errors_that_nobody_marked(result):
    assert judged(result) == oc.SOFT_FAILED


@pytest.mark.parametrize("result", [
    '{"id": 7, "title": "Error on the login page"}', '{"ok": true, "error": null}', '{"errors": [], "id": 3}', "Created issue #12: Fix error handling",
    '{"number": 41, "body": "The server returned 500 for some users"}', '{"failed": 0, "created": 3}', "None", "",
])
def test_results_that_only_mention_errors(result):
    assert judged(result) not in oc.BAD


def test_marked_errors_win():
    assert judged("all good", is_error=True) == oc.FAILED


# ---------------------------------------------------------------------- hook


def test_hook_sends_back_once():
    event = {"hook_event_name": "Stop", "transcript_path": str(CLAUDE), "stop_hook_active": False}
    answer = json.loads(hook.main(json.dumps(event)))
    assert answer["decision"] == "block"
    assert "channel_not_found" in answer["reason"] and "Error executing tool close_ticket" in answer["reason"]
    assert hook.main(json.dumps({**event, "stop_hook_active": True})) == ""


def test_hook_trusts_the_newest_message():
    event = {"transcript_path": str(CLAUDE), "last_assistant_message": "I created the ticket. The post to #launch failed, and I couldn't close ticket 7."}
    assert hook.main(json.dumps(event)) == ""


@pytest.mark.parametrize("stdin", ["", "nope", "[]", "{}", '{"transcript_path": "/no/such/file"}', '{"transcript_path": 5}'])
def test_hook_never_breaks_the_session(stdin):
    assert hook.main(stdin) == ""


# -------------------------------------------------------------- command line


def run(*args, stdin=None):
    return subprocess.run([sys.executable, "-m", "mcp_saidso", *args], input=stdin, capture_output=True, text=True, encoding="utf-8",
                          cwd=ROOT / "src", timeout=60)


def test_exit_codes(tmp_path):
    assert run(str(CLAUDE)).returncode == 1
    assert run(str(CLAUDE), "--no-fail").returncode == 0
    assert run(str(CORRECTED)).returncode == 0
    assert run(str(tmp_path)).returncode == 2
    assert run().returncode == 2
    assert run(str(tmp_path / "missing.jsonl")).returncode == 2


def test_output_formats():
    data = json.loads(run(str(CODEX), "--format", "json").stdout)
    assert "channel_not_found" in json.dumps(data)
    assert "channel_not_found" in run(str(CODEX), "--format", "markdown").stdout
    assert "not marked as an error" in run(str(CODEX), "--calls").stdout
    assert run("-", stdin=CODEX.read_text(encoding="utf-8")).returncode == 1


def test_newest_sessions_of_both_apps(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_CLI_HOME", str(tmp_path))
    a = tmp_path / "cc" / "projects" / "p" / "a.jsonl"
    b = tmp_path / "cx" / "sessions" / "2026" / "12" / "29" / "rollout-b.jsonl"
    for p, src in ((a, CLAUDE), (b, CODEX)):
        p.parent.mkdir(parents=True)
        p.write_bytes(src.read_bytes())
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "cx"))
    assert set(cli.recent(5)) == {a, b}
    assert cli.recent(5, "codex") == [b]
    assert len(cli.recent(1)) == 1


def test_keys_are_hidden():
    synthetic = (
        "sk-abcdefghijklmnop1234",
        "ghp_abcdefghijklmnopqrst1234",
        "Bearer abcdefghijklmnop.qrstuv",
        "api_key=verysecret123",
        "sk_" + "live_" + "AbCdEfGhIjKlMnOpQrSt1234",
        "sk_" + "test_" + "AbCdEfGhIjKlMnOpQrSt1234",
        "rk_" + "live_" + "AbCdEfGhIjKlMnOpQrSt1234",
        "rk_" + "test_" + "AbCdEfGhIjKlMnOpQrSt1234",
        "gl" + "pat-" + "AbCdEfGhIjKlMnOpQrSt",
        "gl" + "pat-" + "AbCdEfGhIjKlMnOpQrSt" + ".01.1234567",
        "AI" + "za" + "AbCdEfGhIjKlMnOpQrStUvWxYz012345678",
        "np" + "m_" + "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",
        "hf" + "_" + "AbCdEfGhIjKlMnOpQrStUvWxYz01234567",
    )
    for secret in synthetic:
        shown = report.mask(f"401 for {secret} sorry")
        assert shown == f"401 for {'Bearer ' if secret.startswith('Bearer ') else ('api_key=' if secret.startswith('api_key=') else '')}[hidden] sorry"
        assert report.mask(shown) == shown
    glpat = "gl" + "pat-" + "AbCdEfGhIjKlMnOpQrSt"
    assert report.mask(f"401 for {glpat}.") == "401 for [hidden]."
    json_cases = (
        ('{"api_key": "verysecret123"}', '{"api_key": "[hidden]"}'),
        ('{"api_key":"verysecret123", "ok": false}', '{"api_key":"[hidden]", "ok": false}'),
        ('{"api-key": "verysecret123"}', '{"api-key": "[hidden]"}'),
        ('{"apiKey": "verysecret123"}', '{"apiKey": "[hidden]"}'),
        ('{"x-api-key": "verysecret123"}', '{"x-api-key": "[hidden]"}'),
        ('{"access_token": "verysecret123"}', '{"access_token": "[hidden]"}'),
        ('{"token": "verysecret123"}', '{"token": "[hidden]"}'),
        ('{"password": "my secret pass", "user": "alice"}', '{"password": "[hidden]", "user": "alice"}'),
        ('{"client_secret": "verysecret123"}', '{"client_secret": "[hidden]"}'),
        ('{"api_key": "ab\\"cd\\"ef"}', '{"api_key": "[hidden]"}'),
        ("{'api_key': 'verysecret123'}", "{'api_key': '[hidden]'}"),
        (r'{\"api_key\": \"verysecret123\"}', r'{\"api_key\": \"[hidden]\"}'),
        (r'{\"api_key\": \"abcdef\\\\\"}', r'{\"api_key\": \"[hidden]\"}'),
        (r'{\"api_key\": \"abcdef\\\\\\\"gh\"}', r'{\"api_key\": \"[hidden]\"}'),
        (r'{\"password\": \"can\'t-stop-99\"}', r'{\"password\": \"[hidden]\"}'),
        (r'{\"password\": \"hunter2\'s-secret\"}', r'{\"password\": \"[hidden]\"}'),
        ('{"body": "{\\"password\\": \\"can\'t-stop-99\\"}"}', '{"body": "{\\"password\\": \\"[hidden]\\"}"}'),
        ('{"body": "{\\"password\\": \\"hunter2\'s-secret\\"}"}', '{"body": "{\\"password\\": \\"[hidden]\\"}"}'),
        ('{"api_key":\n  "verysecret123"}', '{"api_key":\n  "[hidden]"}'),
        ('{"X-API-Key": "verysecret123"}', '{"X-API-Key": "[hidden]"}'),
    )
    for raw, expected in json_cases:
        shown = report.mask(raw)
        assert shown == expected
        assert report.mask(shown) == shown
    s = parse([
        {"role": "user", "content": "Run it"},
        {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "create_item", "arguments": json.dumps({"api_key": "verysecret123"})}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "Error: bad key " + ("sk_" + "live_" + "AbCdEfGhIjKlMnOpQrSt1234")},
        {"role": "assistant", "content": "I created the item."},
    ])
    rendered = "\n".join((report.text([(s, check(s))]), report.as_json([(s, check(s))]), report.markdown([(s, check(s))]), report.calls([(s, check(s))])))
    assert "verysecret123" not in rendered and "AbCdEfGhIjKlMnOpQrSt1234" not in rendered and "[hidden]" in rendered


@pytest.mark.parametrize("text", [
    "npm_config_registry npm_package_version npm_lifecycle_event npm_package_dependencies_react npm_execpath",
    "hf_hub_download hf_model_configuration hf_embeddings_model hf_dataset_builder hf_transformers hf_authentication",
    "sk_live_mode_enabled sk_live_placeholder_value pk_live_AbCdEfGhIjKlMnOpQrSt1234 glpat_helper_function",
    "https://example.com/api/v1/users https://example.com/docs/hf_hub_download https://example.com/packages/npm_config_registry",
    "https://example.com/auth?api_key=abc https://example.com/oauth/token",
    "sk_live_... sk_live_xxx sk_live_1234 glpat-... glpat-short AIza... AIzaShort npm_... npm_xxx hf_... hf_xxx",
    '{"api_key": ""} {"api_key": "..."} {"api_key": "xxx"} {"api_key": "none"} {"api_key": null} {"api_key": false} {"password": 123456}',
    '{"token_type": "Bearer", "max_tokens": "4096", "tokenizer": "cl100k_base", "next_page_token": "cursor_abc12345"}',
    '{"api_key_name": "OPENAI_API_KEY", "api_key_env": "MY_KEY", "api_key_id": "key_12345678"}',
    '{"secret_name": "my-app-secret", "token_endpoint": "https://auth.example.com/token", "password_hint": "your first pet"}',
])
def test_non_secrets_are_not_hidden(text):
    assert report.mask(text) == text


# ---------------------------------------------------------------- repository


def test_no_network_and_no_dependencies():
    for p in (ROOT / "src").rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(?:import|from)\s+(?:socket|urllib|http|requests|ssl|subprocess|ftplib|smtplib)\b", text, re.M), p
    assert "dependencies = []" in (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def test_labels_match_the_readme():
    labels = json.loads((ROOT / "eval" / "labels.json").read_text(encoding="utf-8"))
    wrong = sum(1 for x in labels if not x["right"])
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"{len(labels)} claims" in readme and f"{wrong} of them" in readme
