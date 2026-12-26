"""
Tests for searching and answering, with a fake Claude
"""

from fakes import api_error


def user(question, source_ids=()):
    from ask import ChatMessage
    return ChatMessage(role="user", content=question, source_ids=list(source_ids))


def assistant(answer):
    from ask import ChatMessage
    return ChatMessage(role="assistant", content=answer)


def source_ids(response):
    return [source.id for source in response.sources]


# --- Search -------------------------------------------------------------------

def test_written_queries_find_what_the_question_misses(claude):
    from ask import chat
    assert "p554-0001" not in source_ids(chat([user("What if I'm 66?")]))
    claude.queries = ["enhanced deduction for seniors"]
    assert "p554-0001" in source_ids(chat([user("What if I'm 66?")]))


def test_still_answers_and_logs_why_when_queries_fail(claude, caplog):
    from ask import chat
    claude.query_error = api_error("Your credit balance is too low")
    response = chat([user("What filing status should I use?")])
    assert response.answer == "The answer is 42."
    assert response.sources
    assert "credit balance is too low" in caplog.text


def test_section_that_matches_the_question_is_added_whole(claude):
    from ask import chat
    claude.queries = ["car loan interest deduction"]
    ids = source_ids(chat([user("I bought a car. Is that deductible?")]))
    start = ids.index("i1040-0001")
    assert ids[start:start + 3] == ["i1040-0001", "i1040-0002", "i1040-0003"]     # in page order


def test_section_is_not_added_when_its_title_is_about_something_else(claude):
    from ask import chat
    claude.queries = ["you may be able to"]      # finds the opening, but not by its topic
    ids = source_ids(chat([user("What filing status should I use?")]))
    assert "i1040-0001" in ids
    assert "i1040-0003" not in ids


# --- Conversations ------------------------------------------------------------

def test_follow_up_sends_the_same_passages_again(claude):
    from ask import chat
    question = "What filing status should I use?"
    first = chat([user(question)])
    chat([user(question, source_ids(first)), assistant(first.answer), user("What if I'm married?")])
    sent_first, sent_second = (r["messages"] for r in claude.answer_requests)
    assert [m["role"] for m in sent_second] == ["user", "assistant", "user"]
    assert sent_second[0] == sent_first[0]      # identical, so prompt caching works


# --- Streaming ----------------------------------------------------------------

def stream(client, question="What filing status should I use?"):
    """The (event, data) pairs the browser receives."""
    import json
    response = client.post("/chat/stream", json={"messages": [{"role": "user", "content": question}]})
    assert response.status_code == 200
    events = []
    for block in response.text.strip().split("\n\n"):
        event, data = block.split("\n")
        events.append((event.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


def test_stream_sends_sources_then_text_then_done(client):
    events = stream(client)
    assert [name for name, _ in events] == ["sources", "text", "text", "done"]
    assert events[-1][1]["answer"] == "The answer is 42."


def test_refusal_replaces_the_streamed_text(client, claude):
    from prompts import REFUSAL_ANSWER
    claude.stop_reason = "refusal"
    assert stream(client)[-1][1]["answer"] == REFUSAL_ANSWER


def test_failure_partway_sends_an_error_without_the_details(client, claude, caplog):
    claude.answer_error = api_error("Your credit balance is too low")
    events = stream(client)
    assert events[-1] == ("error", {"message": "LLM request failed"})
    assert "credit balance is too low" in caplog.text


def test_chat_failure_is_logged_and_hidden_from_the_visitor(client, claude, caplog):
    claude.answer_error = api_error("Your credit balance is too low")
    response = client.post("/chat", json={"messages": [{"role": "user", "content": "What is HOH?"}]})
    assert response.status_code == 502
    assert "credit" not in response.text
    assert "credit balance is too low" in caplog.text
