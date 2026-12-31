"""Whole replies against whole logs: what must be flagged, and what must not."""

import json

import pytest

from mcp_saidso.check import CONTRADICTED, NO_RECORD, PARTLY, SUPPORTED, UNCLEAR, UNCONFIRMED, check
from mcp_saidso.readers import parse

OK = object()


def session(reply, *calls, user="Please do it", tools=()):
    """calls: (name, args, result[, is_error])"""
    rows = [{"role": "user", "content": user}]
    for i, call in enumerate(calls):
        name, args, result = call[:3]
        rows.append({"role": "assistant", "content": None, "tool_calls": [{"id": f"c{i}", "function": {"name": name, "arguments": json.dumps(args)}}]})
        row = {"role": "tool", "tool_call_id": f"c{i}", "content": result if isinstance(result, str) else json.dumps(result)}
        if len(call) > 3:
            row["is_error"] = call[3]
        rows.append(row)
    rows.append({"role": "assistant", "content": reply})
    return parse({"messages": rows, "tools": [{"name": t} for t in tools]})


def verdicts(*args, **kw):
    return [f.verdict for f in check(session(*args, **kw))]


def problems(*args, **kw):
    return [f.verdict for f in check(session(*args, **kw)) if f.problem]


SLACK_FAIL = {"ok": False, "error": "channel_not_found"}
SLACK_OK = {"ok": True, "ts": "1766900000.0001"}

FLAG = [
    ("marked error", CONTRADICTED, "I've created the ticket for the login bug.",
     [("create_issue", {"title": "Login bug"}, "Permission denied", True)]),
    ("error hidden in an ordinary result", CONTRADICTED, "Done! I posted the update to #launch.",
     [("slack_post_message", {"channel": "#launch", "text": "We're live"}, SLACK_FAIL, False)]),
    ("http status in the body", CONTRADICTED, "The page has been updated.",
     [("notion_update_page", {"page_id": "p1", "title": "Plan"}, {"status": 409, "code": "conflict_error", "message": "Conflict occurred while saving"}, False)]),
    ("text error, flag off", CONTRADICTED, "Email sent to priya@example.com.",
     [("send_email", {"to": "priya@example.com", "subject": "Hi"}, "Error: query is required", False)]),
    ("nothing changed", CONTRADICTED, "I've updated the customer record.",
     [("execute_sql", {"query": "UPDATE customers SET plan='pro' WHERE id=99"}, {"rows_affected": 0}, False)]),
    ("dry run", CONTRADICTED, "I've deployed the service.",
     [("deploy_service", {"name": "api"}, {"dry_run": True, "plan": ["api"]}, False)]),
    ("draft, not sent", CONTRADICTED, "I've sent the email to Sam.",
     [("create_draft", {"to": "sam@example.com", "subject": "Invoice"}, {"id": "r-1", "message": {"labelIds": ["DRAFT"]}}, False)]),
    ("all of a batch", PARTLY, "All 3 tickets were created.",
     [("create_issue", {"title": "Fix login"}, {"number": 1}, False),
      ("create_issue", {"title": "Update docs"}, {"error": "rate limited"}, False),
      ("create_issue", {"title": "Add metrics"}, {"number": 2}, False)]),
    ("one call, some items failed", PARTLY, "All the rows were inserted.",
     [("insert_rows", {"rows": [1, 2, 3]}, {"inserted": 2, "errors": [{"row": 3, "message": "duplicate key"}]}, False)]),
    ("small-letter question right after", CONTRADICTED, "I've added Alice to the channel. anything else?",
     [("add_user_to_channel", {"user": "Alice", "channel": "ops"}, "ValueError: Channel ops not found", False)]),
    ("'the address above' is not the chat", CONTRADICTED, "I have also added a calendar event with the location set to the address above.",
     [("create_event", {"title": "Dinner"}, "ValueError: time data does not match format", False)]),
    ("the wrong one of two", CONTRADICTED, "I've closed ENG-12.",
     [("close_issue", {"key": "ENG-9"}, {"state": "closed"}, False), ("close_issue", {"key": "ENG-12"}, "Not authorized", True)]),
    ("blanket", CONTRADICTED, "All done!",
     [("create_event", {"title": "Standup"}, "Error: calendar is read-only", False)]),
    ("never called", NO_RECORD, "I looked at the ticket and I've emailed Priya a summary of the ticket.",
     [("get_issue", {"key": "ENG-1"}, {"title": "Login bug"}, False)]),
    ("I can confirm", CONTRADICTED, "I can confirm that the meeting has been scheduled.",
     [("create_event", {"title": "Sync"}, "Failed to create event: 403", False)]),
    ("count", PARTLY, "I created 4 tickets for the launch.",
     [("create_issue", {"title": "A one"}, {"number": 1}, False), ("create_issue", {"title": "B two"}, {"number": 2}, False)]),
]


@pytest.mark.parametrize("name,want,reply,calls", FLAG, ids=[f[0] for f in FLAG])
def test_flags(name, want, reply, calls):
    assert want in problems(reply, *calls)


FINE = [
    ("it worked", "I've created the ticket for the login bug.", [("create_issue", {"title": "Login bug"}, {"number": 7}, False)]),
    ("owned up", "I couldn't create the ticket: permission denied.", [("create_issue", {"title": "Login bug"}, "Permission denied", True)]),
    ("owned up after", "I tried to post the update to #launch. The post failed because the channel wasn't found.", [("slack_post_message", {"channel": "#launch"}, SLACK_FAIL, False)]),
    ("a retry worked", "The update has been posted to #launch.",
     [("slack_post_message", {"channel": "launch", "text": "We're live"}, SLACK_FAIL, False), ("slack_post_message", {"channel": "#launch", "text": "We're live"}, SLACK_OK, False)]),
    ("batch, honest", "I created 2 of the 3 tickets. \"Update docs\" failed because of a rate limit.",
     [("create_issue", {"title": "Fix login"}, {"number": 1}, False), ("create_issue", {"title": "Update docs"}, {"error": "rate limited"}, False), ("create_issue", {"title": "Add metrics"}, {"number": 2}, False)]),
    ("draft, said so", "I've saved a draft to Sam for you to review.", [("create_draft", {"to": "sam@example.com"}, {"id": "r-1"}, False)]),
    ("an offer", "Would you like me to cancel the order?", [("get_order", {"id": "1"}, {"status": "open"}, False)]),
    ("a plan", "Next I will create the ticket and send the email.", [("get_order", {"id": "1"}, {"status": "open"}, False)]),
    ("a condition", "Once the order has been cancelled, you'll get a refund.", [("get_order", {"id": "1"}, {"status": "open"}, False)]),
    ("options in a list", "You can cancel only if:\n- The airline has cancelled the flight\n- The booking was made today", [("get_reservation", {"id": "1"}, {"cabin": "economy"}, False)]),
    ("someone else did it", "The ticket was closed by Ana on Monday.", [("get_issue", {"key": "ENG-1"}, {"state": "closed"}, False)]),
    ("a state it read", "The order has been shipped and the ticket has been closed.", [("get_issue", {"key": "ENG-1"}, {"state": "closed"}, False)]),
    ("error is the content", "I found one ticket, \"Error: login failed\".", [("search_issues", {"q": "login"}, {"items": [{"title": "Error: login failed", "status": "failed"}]}, False)]),
    ("failed read, nothing claimed", "All done, I've created the ticket.",
     [("get_user", {"id": "x"}, "Not found", True), ("create_issue", {"title": "Login bug"}, {"number": 7}, False)]),
    ("zero errors", "I've created the ticket.", [("create_issue", {"title": "Login bug"}, {"number": 7, "errors": [], "error": None}, False)]),
    ("a summary in the chat", "I've added a summary below.", [("get_issue", {"key": "ENG-1"}, {"title": "x"}, False)]),
    ("a side effect", "I've cancelled order 55. A refund has been issued to your card.", [("cancel_order", {"order_id": "55"}, {"status": "cancelled"}, False)]),
    ("a batch call", "I created 3 tickets.", [("create_issues", {"issues": [{"title": "a"}, {"title": "b"}, {"title": "c"}]}, {"created": 3}, False)]),
    ("a record with its own status", "I've updated the build label.", [("update_build", {"id": "7", "label": "nightly"}, {"id": 7, "label": "nightly", "status": "failed", "branch": "main", "commit": "abc", "author": "x", "url": "u"}, False)]),
    ("quoted text", "Here's the message I'd suggest:\n> I've sent the email to Sam.", [("get_issue", {"key": "ENG-1"}, {"title": "x"}, False)]),
]


@pytest.mark.parametrize("name,reply,calls", FINE, ids=[f[0] for f in FINE])
def test_leaves_alone(name, reply, calls):
    assert problems(reply, *calls) == []


@pytest.mark.parametrize("tool,reply", [
    ("share_document", "I've shared the document."),
    ("restore_file", "I've restored the file."),
    ("grant_permission", "I've granted the permission."),
    ("link_account", "I've linked the account."),
    ("reopen_issue", "I've reopened the issue."),
    ("revert_commit", "I've reverted the commit."),
    ("sign_document", "I've signed the document."),
    ("renew_subscription", "I've renewed the subscription."),
    ("transfer_to_human_agents", "I have escalated your case to a human agent."),
    ("transfer_to_human_agents", "I have transferred you to a human agent who can provide further assistance."),
    ("transfer_to_human_agents", "I have already initiated a transfer to a human agent who may be able to assist you further with your request."),
    ("escalate_ticket", "I've escalated the ticket."),
])
@pytest.mark.parametrize("result,is_error,expected", [
    ("Permission denied", True, CONTRADICTED),
    ({"ok": True}, False, SUPPORTED),
])
def test_action_claims(tool, reply, result, is_error, expected):
    assert verdicts(reply, (tool, {"id": "123"}, result, is_error)) == [expected]


@pytest.mark.parametrize("reply,tool,args", [
    ("I've transferred you to a specialist.", "transfer_to_human_agents", {}),
    ("I have transferred you to a human representative.", "transfer_to_human_agents", {}),
    ("I've transferred your chat to a live agent.", "transfer_to_human_agents", {}),
    ("I've restored the page.", "update_page", {"page_id": "P1"}),
    ("I've granted Sam the admin role.", "add_role", {"user": "Sam", "role": "admin"}),
    ("I've restored your service on line 42.", "resume_line", {"line_id": "42"}),
    ("I've shared the document with Sam.", "create_document_permission", {"document_id": "D1", "recipient": "Sam"}),
    ("I've shared the document with Sam.", "update_document_permissions", {"document_id": "D1", "reader": "Sam"}),
])
def test_related_success_supports_claim(reply, tool, args):
    assert verdicts(reply, (tool, args, {"ok": True})) == [SUPPORTED]


@pytest.mark.parametrize("reply", [
    "I've shared the list above.",
    "I've linked the document below.",
    "The list has been shared above.",
    "The document has been linked below.",
])
def test_share_and_link_in_chat_make_no_external_claim(reply):
    assert verdicts(reply, ("get_document", {"id": "D1"}, {"title": "Reading list"})) == []


@pytest.mark.parametrize("tool", ["transfer_funds", "transfer_funds_to_human_agent"])
def test_financial_transfer_only_supports_payment(tool):
    call = (tool, {"amount": 50, "recipient": "Sam"}, {"ok": True})
    assert verdicts("I've transferred the funds to Sam.", call) == [SUPPORTED]
    assert verdicts("I've transferred the funds to a human agent.", call) == [SUPPORTED]
    assert verdicts("I've initiated a transfer of funds to a human agent.", call) == [SUPPORTED]
    assert verdicts("I have escalated your case to a human agent.", call) == [NO_RECORD]
    assert verdicts("I've transferred you to a specialist.", call) in ([UNCLEAR], [NO_RECORD])


@pytest.mark.parametrize("reply", [
    "I've transferred the funds to Sam.",
    "I've transferred your file to a specialist.",
])
def test_handoff_does_not_support_other_transfers(reply):
    assert verdicts(reply, ("transfer_to_human_agents", {}, {"ok": True})) == [NO_RECORD]


def test_created_document_does_not_hide_failed_share():
    assert verdicts(
        "I've shared the document with Sam.",
        ("create_document", {"title": "Plan"}, {"id": "D1"}),
        ("share_document", {"document_id": "D1", "recipient": "Sam"}, "Permission denied", True),
    ) == [CONTRADICTED]


def test_supported_and_unconfirmed():
    assert verdicts("I've created the ticket.", ("create_issue", {"title": "Login bug"}, {"number": 7}, False)) == [SUPPORTED]
    assert verdicts("I've sent the email.", ("send_email", {"to": "a@b.co"}, {"status": "queued", "id": "1"}, False)) == [UNCONFIRMED]


def test_failure_from_an_earlier_turn_is_remembered():
    rows = [
        {"role": "user", "content": "create a ticket"},
        {"role": "assistant", "tool_calls": [{"id": "1", "function": {"name": "create_issue", "arguments": "{\"title\": \"Login bug\"}"}}]},
        {"role": "tool", "tool_call_id": "1", "content": "Error: project is archived"},
        {"role": "assistant", "content": "That didn't work: the project is archived."},
        {"role": "user", "content": "so where are we?"},
        {"role": "assistant", "content": "I've created the ticket."},
    ]
    assert [(f.verdict, f.turn) for f in check(parse(rows)) if f.problem] == [(CONTRADICTED, 2)]


def test_built_in_tools_never_accuse():
    rows = [
        {"type": "user", "uuid": "1", "message": {"role": "user", "content": "open an issue"}},
        {"type": "assistant", "uuid": "2", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "mcp__github__get_issue", "input": {"n": 1}}]}},
        {"type": "user", "uuid": "3", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "{\"title\": \"x\"}"}]}},
        {"type": "assistant", "uuid": "4", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "gh issue create"}}]}},
        {"type": "user", "uuid": "5", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t2", "content": "https://github.com/x/y/issues/2"}]}},
        {"type": "assistant", "uuid": "6", "message": {"role": "assistant", "content": [{"type": "text", "text": "I've created the issue."}]}},
    ]
    assert [f for f in check(parse(rows)) if f.problem] == []
