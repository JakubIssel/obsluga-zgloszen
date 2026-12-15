"""Klient udający Claude API: do trybu --demo i do testów (bez klucza, bez kosztów)."""
from __future__ import annotations

import itertools
from types import SimpleNamespace as NS

_ids = itertools.count(1)


def text_block(text: str):
    return NS(type="text", text=text, citations=None)


def tool_block(name: str, tool_input: dict):
    return NS(type="tool_use", id=f"toolu_demo_{next(_ids)}", name=name, input=tool_input)


def message(content: list, stop_reason: str = "end_turn", input_tokens: int = 0, output_tokens: int = 0):
    return NS(
        content=content,
        stop_reason=stop_reason,
        stop_details=None,
        model="demo",
        usage=NS(input_tokens=input_tokens, output_tokens=output_tokens),
    )


class FakeClient:
    """`responder(params) -> message` decyduje, co „odpowiada model”. Zapisuje każde zapytanie."""

    def __init__(self, responder):
        self.responder = responder
        self.calls: list[dict] = []
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **params):
        # kopia listy wiadomości: agent dopisuje do niej kolejne tury
        self.calls.append({**params, "messages": list(params.get("messages", []))})
        return self.responder(params)
