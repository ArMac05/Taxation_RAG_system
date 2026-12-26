"""
Tests for the checks on what the browser sends
"""

import pytest


def ask_question(text):
    return {"role": "user", "content": text}


def answer(text):
    return {"role": "assistant", "content": text}


def send(client, *messages):
    return client.post("/chat", json={"messages": list(messages)}).status_code


def test_normal_question_is_accepted(client):
    assert send(client, ask_question("What is head of household?")) == 200


def test_longest_question_is_accepted(client):
    assert send(client, ask_question("x" * 500)) == 200


def test_tenth_question_is_accepted(client):
    nine_turns = [ask_question("A question"), answer("An answer")] * 9
    assert send(client, *nine_turns, ask_question("The tenth question")) == 200


def test_follow_up_accepts_every_source_an_answer_can_have(client):
    from ask import TOP_k
    from config import MAX_SECTION_PASSAGES
    most = TOP_k + MAX_SECTION_PASSAGES     # the search results and a whole section
    first = {**ask_question("A question"), "source_ids": [f"p17-{i:04d}" for i in range(most)]}
    assert send(client, first, answer("An answer"), ask_question("Another question")) == 200


BAD_CONVERSATIONS = {
    "nothing": [],
    "question too short": [ask_question("hi")],
    "question too long": [ask_question("x" * 501)],
    "ends with an answer": [ask_question("A question"), answer("An answer")],
    "starts with an answer": [answer("An answer"), ask_question("A question")],
    "two questions in a row": [ask_question("A question"), ask_question("Another question")],
    "eleventh question": [ask_question("A question"), answer("An answer")] * 10 + [ask_question("One more")],
    "made-up source id": [{**ask_question("A question"), "source_ids": ["../../etc"]},
                          answer("An answer"), ask_question("Another question")],
}


@pytest.mark.parametrize("messages", BAD_CONVERSATIONS.values(), ids=BAD_CONVERSATIONS.keys())
def test_bad_conversation_is_rejected(client, claude, messages):
    assert send(client, *messages) == 422
    assert claude.answer_requests == []     # rejected before spending anything
