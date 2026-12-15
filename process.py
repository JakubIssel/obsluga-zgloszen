"""Przetwarza skrzynkę (folder z plikami .eml): zgłoszenia do CSV, szkice odpowiedzi do outbox/."""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

import llm
from llm import excel_safe
from triage import demo_client, parse_eml, triage

HERE = Path(__file__).parent
COLUMNS = [
    "message_id", "otrzymano", "od", "temat", "kategoria", "pilnosc", "odpowiedz_do", "nastroj",
    "do_czlowieka", "podsumowanie", "klient", "firma", "nr_zamowienia", "nr_faktury", "kwota", "uzasadnienie", "reguly",
]


def already_processed(csv_path: Path) -> set[str]:
    if not csv_path.exists():
        return set()
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        return {row["message_id"] for row in csv.DictReader(f, delimiter=";")}


def to_row(t: dict) -> list:
    e = t["email"]
    # Nadawca i temat pochodzą od obcych osób: excel_safe nie pozwala, żeby „=HYPERLINK(...)” stało się formułą.
    return [excel_safe(v) for v in (
        e["message_id"], e["received"], e["sender"], e["subject"], t["category"], t["priority"], t["respond_by"],
        t["sentiment"], "tak" if t["needs_human"] else "nie", t["summary"], t["customer_name"], t["company"],
        t["order_number"], t["invoice_number"], f"{t['amount']:.2f}", t["reason"], t["rules"],
    )]


def save_draft(t: dict, outbox: Path) -> Path | None:
    if not t["draft_reply"]:
        return None
    outbox.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^\w.-]", "_", t["email"]["message_id"]).strip("_")
    path = outbox / f"{safe_id}.md"
    path.write_text(
        f"Do: {t['email']['sender']}\nTemat: Re: {t['email']['subject']}\n"
        f"Status: SZKIC{' (wymaga decyzji pracownika)' if t['needs_human'] else ''}\n\n{t['draft_reply']}\n",
        encoding="utf-8",
    )
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sortuje maile ze skrzynki kontaktowej.")
    parser.add_argument("inbox", nargs="?", default=str(HERE / "inbox"))
    parser.add_argument("--out", default=str(HERE / "output"))
    parser.add_argument("--model", default=None)
    parser.add_argument("--demo", action="store_true", help="bez API: odpowiedzi z samples/demo_responses.json")
    args = parser.parse_args(argv)
    llm.safe_console()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / "zgloszenia.csv"
    seen = already_processed(csv_path)
    client = demo_client(HERE / "samples" / "demo_responses.json") if args.demo else llm.make_client()

    new_file = not csv_path.exists()
    processed = 0
    with open(csv_path, "a", encoding="utf-8-sig" if new_file else "utf-8", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        if new_file:
            writer.writerow(COLUMNS)
        for path in sorted(Path(args.inbox).glob("*.eml")):
            try:
                email = parse_eml(path)
                if email.message_id in seen:
                    continue  # ten mail był już przetworzony
                t = triage(client, email, model=args.model)
            except Exception as exc:
                print(f"[BŁĄD] {path.name}: {exc}", file=sys.stderr)
                continue
            writer.writerow(to_row(t))
            draft = save_draft(t, out / "outbox")
            processed += 1
            flag = "  ⚑ do człowieka" if t["needs_human"] else ""
            print(f"{t['priority']:9} {t['category']:20} {email.subject[:48]:48}{flag}")
            if t["rules"]:
                print(f"          {t['rules']}")
            if draft:
                print(f"          szkic: {draft.name}")

    print(f"\nNowych zgłoszeń: {processed}. Tabela: {csv_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
