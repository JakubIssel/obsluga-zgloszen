"""Cienka warstwa nad Claude API: wybór modelu, fallback przy odmowie, kontrola stop_reason."""
from __future__ import annotations

import os

MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")

# Serwerowy fallback: gdy model odmówi (np. fałszywy alarm filtrów bezpieczeństwa),
# API samo powtarza zapytanie na innym modelu w ramach tego samego wywołania.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
_FALLBACK_MODELS = {
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
    "claude-fable-5-2",
    "claude-fable-5-1",
}

# Cena za 1 mln tokenów (wejście, wyjście) w USD, do szacowania kosztu.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


class RefusalError(RuntimeError):
    """Model odmówił odpowiedzi (stop_reason == "refusal")."""


def make_client():
    """Klient czyta ANTHROPIC_API_KEY albo profil z `ant auth login`."""
    import anthropic

    return anthropic.Anthropic()


def create_message(client, *, model: str | None = None, **params):
    model = model or MODEL
    if model in _FALLBACK_MODELS:
        return client.beta.messages.create(
            model=model, betas=[FALLBACK_BETA], fallbacks="default", **params
        )
    return client.beta.messages.create(model=model, **params)


def check_stop(response) -> None:
    if response.stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        raise RefusalError(f"Model odmówił odpowiedzi: {getattr(details, 'explanation', '')}")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("Odpowiedź ucięta na limicie max_tokens.")


def text_of(response) -> str:
    return "".join(b.text for b in response.content if b.type == "text")


def cost_usd(response) -> float | None:
    """Koszt odpowiedzi według modelu, który faktycznie odpowiedział (po fallbacku może to być inny model)."""
    model = getattr(response, "model", None)
    usage = getattr(response, "usage", None)
    if model not in PRICES or usage is None:
        return None
    price_in, price_out = PRICES[model]
    return (usage.input_tokens * price_in + usage.output_tokens * price_out) / 1_000_000


def safe_console() -> None:
    """Na Windows wyjście przekierowane do pliku albo potoku ma kodowanie cp1250, w którym nie ma znaków
    takich jak ≠ czy →. Zamiast przerywać program, takie znaki zostają zastąpione."""
    import sys

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


def excel_safe(value):
    """Tekst zaczynający się od =, +, -, @ Excel wykonuje jako formułę. Dane z zewnątrz (maile, faktury)
    dostają wtedy apostrof na początku i zostają zwykłym tekstem."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value
