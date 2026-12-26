"""
Stand-ins for the slow, paid or missing parts of the app: Claude, the embedding model
and the vector database. They have the same shape as the real ones, so the app's code
can't tell the difference.
"""

import json
import math
from types import SimpleNamespace

import anthropic
import httpx2 as httpx      # the version Claude's own package uses


def api_error(message="Your credit balance is too low"):
    """The error the real API raises when there are no credits."""
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.BadRequestError(message, response=httpx.Response(400, request=request), body=None)


def message(text, stop_reason="end_turn"):
    """A finished reply, with only the parts the app reads."""
    usage = SimpleNamespace(model_dump=lambda mode=None: {"input_tokens": 1, "output_tokens": 1})
    return SimpleNamespace(model="fake-claude", stop_reason=stop_reason, usage=usage,
                           content=[SimpleNamespace(type="text", text=text)])


class FakeClaude:
    """
    Set what it should say, use the app, then look at what the app sent:
        claude.queries = ["..."]     search queries the small model writes
        claude.pieces = ["a", "b"]   the answer, in the pieces it streams
        claude.query_error / claude.answer_error = api_error()     make a call fail
        claude.query_requests / claude.answer_requests             what the app sent
    """

    def __init__(self):
        self.queries = []
        self.pieces = ["The answer ", "is 42."]
        self.stop_reason = "end_turn"
        self.query_error = None
        self.answer_error = None
        self.query_requests = []
        self.answer_requests = []
        # The app calls llm.messages.create for queries, and llm.beta.messages for answers
        self.messages = SimpleNamespace(create=self._write_queries)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._answer, stream=self._stream))

    def with_options(self, **options):
        return self

    def _write_queries(self, **request):
        self.query_requests.append(request)
        if self.query_error:
            raise self.query_error
        return message(json.dumps({"queries": self.queries}))

    def _answer(self, **request):
        self.answer_requests.append(request)
        if self.answer_error:
            raise self.answer_error
        return message("".join(self.pieces), self.stop_reason)

    def _stream(self, **request):
        self.answer_requests.append(request)
        return FakeStream(self)


class FakeStream:
    """What `with llm.beta.messages.stream(...) as stream:` gives the app."""

    def __init__(self, claude):
        self.claude = claude

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    @property
    def text_stream(self):
        yield from self.claude.pieces
        if self.claude.answer_error:        # fails after some text was already sent
            raise self.claude.answer_error

    def get_final_message(self):
        return message("".join(self.claude.pieces), self.claude.stop_reason)


class FakeEmbedder:
    """Texts are similar when they share words. (FakeCollection's search ignores vectors.)"""

    def __init__(self):
        self.words = []

    def encode(self, texts):
        return SimpleNamespace(tolist=lambda: [self._vector(t) for t in texts])

    def _vector(self, text):
        words = set(text.lower().split())
        self.words += [w for w in sorted(words) if w not in self.words]
        length = math.sqrt(len(words)) or 1.0
        return [(w in words) / length for w in self.words] + [0.0] * (1000 - len(self.words))


class FakeCollection:
    """A tiny vector database. Its search always finds the chunks in `found_by_meaning`."""

    def __init__(self, chunks, found_by_meaning, metadata):
        self.chunks = chunks
        self.found_by_meaning = found_by_meaning
        self.metadata = metadata

    def query(self, query_embeddings, n_results, include):
        return {"ids": [self.found_by_meaning[:n_results]]}

    def get(self, ids, include):
        found = [i for i in self.chunks if i in ids]
        return {"ids": found, "documents": [self.chunks[i] for i in found],
                "metadatas": [{"pub_id": i.rsplit("-", 1)[0], "edition": "2025",
                               **self.metadata.get(i, {})} for i in found]}
