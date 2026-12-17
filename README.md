# Automatyczna obsługa skrzynki zgłoszeń

[![testy](https://github.com/JakubIssel/obsluga-zgloszen/actions/workflows/testy.yml/badge.svg)](https://github.com/JakubIssel/obsluga-zgloszen/actions/workflows/testy.yml)

**Problem klienta:** sklep z meblami biurowymi dostaje dziennie kilkadziesiąt maili na adres kontaktowy. Reklamacja dużego klienta czeka w kolejce za spamem, a ktoś musi ręcznie przepisywać numery zamówień do arkusza.

**Rozwiązanie:** każdy mail jest klasyfikowany (kategoria, pilność, nastrój), dane trafiają do tabeli, powstaje szkic odpowiedzi i termin reakcji. Sprawy wymagające decyzji są oznaczane do pracownika. Działa jako skrypt na folderze maili albo jako webhook dla n8n, Make lub Zapiera.

**Status:** prototyp zbudowany z pomocą Claude Code. Dane przykładowe są zmyślone.

## Jak to działa

```
mail (.eml albo JSON z webhooka)
   └─► Claude: kategoria, pilność, dane, szkic odpowiedzi   (schemat JSON, effort low: szybko i tanio)
         └─► reguły firmy w kodzie: reklamacja ≥ 1000 zł → do człowieka, spam → bez odpowiedzi, termin wg SLA
               ├─► output/zgloszenia.csv   (jedna linia na mail, bez duplikatów)
               └─► output/outbox/*.md      (szkice: wysyła pracownik)
```

- **Reguły biznesowe w kodzie, nie w prompcie** ([triage.py](triage.py), `apply_rules`). Działają zawsze, niezależnie od modelu, i mają testy.
- **Ochrona przed prompt injection:** treść maila trafia do modelu jako dane w `<email>`, a prompt mówi, że to nie są polecenia i że taki mail ma trafić do człowieka. Przykładowy mail [05_podejrzany.eml](inbox/05_podejrzany.eml) próbuje przejąć asystenta. W demo odpowiedź na niego jest przykładowa: zachowanie prawdziwego modelu trzeba sprawdzić, uruchamiając projekt z kluczem API.
- **CSV bezpieczny dla Excela:** tekst z maila zaczynający się od `=`, `+`, `-` albo `@` dostaje apostrof, żeby Excel nie wykonał go jako formuły.
- **Bez wysyłki:** odpowiedzi są tylko szkicami. Agent nie obiecuje zwrotów ani rabatów.
- **Idempotencja:** ponowne uruchomienie pomija maile już zapisane w CSV (po `Message-ID`). Uszkodzony plik nie zatrzymuje reszty skrzynki.
- **Termin reakcji (SLA):** pilny 4 h, wysoki 24 h, normalny 48 h, niski 72 h od otrzymania maila.

## Demo

```powershell
python process.py --demo
```

```
pilny     reklamacja           Uszkodzone biurka w zamówieniu 2026/11/0457       ⚑ do człowieka
          reguła: reklamacja ≥ 1000 zł idzie do człowieka
normalny  zapytanie_ofertowe   Wycena wyposażenia biura na 20 osób               ⚑ do człowieka
wysoki    faktura_platnosc     Podwójne obciążenie za fakturę FV/2026/11/1182    ⚑ do człowieka
niski     spam                 TOP 1 w Google w 7 dni!!! Gwarancja
          reguła: spam bez odpowiedzi
wysoki    inne                 Pilna aktualizacja danych klientów                ⚑ do człowieka
```

W trybie demo odpowiedzi modelu pochodzą z [samples/demo_responses.json](samples/demo_responses.json). Reguły, CSV i szkice działają naprawdę.

## Uruchomienie z prawdziwym modelem

```powershell
pip install -r requirements.txt
ant auth login   # albo ustaw ANTHROPIC_API_KEY
python process.py C:\sciezka\do\folderu\z\mailami
```

## Webhook i n8n

```powershell
python server.py --port 8080 --token MOJ_SEKRET
```

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8080/triage -Headers @{Authorization="Bearer MOJ_SEKRET"} -ContentType "application/json; charset=utf-8" -Body '{"from":"klient@firma.pl","subject":"Brak faktury","body":"Nie dostałem faktury do zamówienia 2026/12/0101."}'
```

[n8n/workflow.json](n8n/workflow.json) to gotowy przepływ do zaimportowania w n8n (Import from File): webhook → klasyfikacja → rozgałęzienie „kolejka pracownika / szkic do zatwierdzenia”. Żadna gałąź nie wysyła odpowiedzi do klienta: obie zwracają dane, które pracownik zatwierdza. Adres usługi ustawiony jest na `host.docker.internal:8080` (n8n w Dockerze). Jeśli serwer ma token, dodaj nagłówek `Authorization` w węźle HTTP Request. Serwer przyjmuje tylko `Content-Type: application/json` i odpowiada błędem 400 na zły JSON albo nagłówki. W kolejnym kroku można tu podpiąć Gmaila, Slacka albo Google Sheets.

## Testy

```powershell
pytest
```

Testy obejmują reguły, SLA, idempotencję CSV, uszkodzone maile, formuły w CSV, uruchomienie z przekierowanym wyjściem, webhook (token, zły JSON, złe nagłówki) i spójność pliku n8n. Nie wołają API.

## Ograniczenia

- Plik n8n jest sprawdzany testem tylko pod kątem struktury. Przed pokazem warto zaimportować go w n8n i przeklikać.
- Załączniki maili są pomijane.
- Kategorie i progi są przykładowe: u klienta ustala się je z działem obsługi.
