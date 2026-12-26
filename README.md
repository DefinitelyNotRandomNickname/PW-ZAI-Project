# ML Training Tracker

Aplikacja zbiera metryki z treningów modeli ML i pokazuje je na wspólnym wykresie oraz w tabeli. Wyniki przychodzą wyłącznie przez REST API z zarejestrowanych sensorów. Administrator zarządza seriami i kluczami sensorów, a widok danych jest publiczny.

Backend korzysta z Flask, SQLAlchemy i SQLite. Interfejs to niewielkie SPA w Vue 3 z wykresem Chart.js. API znajduje się w `zai-api-26z.yaml`.

## Uruchomienie lokalne

Wymagany jest Python 3.11+ (na Debianie/Ubuntu także pakiet `python3-venv`). Polecenia poniżej są dla Linuksa i macOS (bash); różnice dla Windows opisano na końcu sekcji.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

Skopiuj konfigurację poleceniem `cp .env.example .env` i ustaw w `.env` własne `ADMIN_PASSWORD` (plik `.env` nie trafia do repozytorium), a następnie przygotuj bazę i konto:

```bash
python -m flask --app mltracker db upgrade
python -m flask --app mltracker create-admin
python -m flask --app mltracker run --debug
```

Aplikacja będzie dostępna pod `http://127.0.0.1:5000`. Konto administratora powstaje tylko po wykonaniu `create-admin`; aplikacja nie tworzy domyślnego hasła przy starcie.

W każdym nowym terminalu trzeba ponownie aktywować środowisko (`source .venv/bin/activate`).

Windows (PowerShell): środowisko tworzy `python -m venv .venv`, a aktywuje `.venv\Scripts\Activate.ps1`. Zmienne ustawia się przez `$env:NAZWA = "wartość"` zamiast `export NAZWA="wartość"`, a długie polecenia łamie znakiem `` ` `` zamiast `\`.

## Dane demonstracyjne

W drugim terminalu, przy działającym serwerze:

```bash
export ADMIN_PASSWORD='hasło ustawione w .env'
ml-tracker-seed --api-url http://127.0.0.1:5000
```

Skrypt loguje się do API, tworzy trzy serie treningowe i rejestruje dla nich sensory, po czym wysyła po 20 historycznych wyników. Nie zapisuje nic bezpośrednio do SQLite. Można go uruchamiać ponownie; istniejące kompletne serie są pomijane.

## Emulator sensora

Klucz pojawia się tylko raz po rejestracji sensora w panelu administratora. Najwygodniej przekazać go zmienną środowiskową:

```bash
export ML_TRACKER_API_KEY='otrzymany-klucz'
export ML_TRACKER_API_URL='http://127.0.0.1:5000'
```

Dane historyczne, np. próbki co godzinę:

```bash
ml-tracker-sensor --count 20 --mode sine --minimum 65 --maximum 95 \
  --start 2026-11-01T08:00:00Z --step 3600
```

Bieżący pomiar co pięć sekund:

```bash
ml-tracker-sensor --count 100 --interval 5 --mode random --minimum 70 --maximum 95
```

Najważniejsze opcje:

- `--api-url` i `--api-key` — adres aplikacji oraz klucz sensora;
- `--count` i `--interval` — liczba żądań i odstęp między nimi;
- `--mode random|sine` — sposób generowania;
- `--minimum`, `--maximum`, `--period`, `--noise` — parametry wartości;
- `--start` i `--step` — początek oraz krok czasowy danych historycznych.

Generator kończy się kodem błędu i pokazuje komunikat z Problem Details, gdy API odrzuci wynik.

## Czyszczenie danych

Wszystkie serie wraz z przypisanymi sensorami i pomiarami można usunąć poleceniem:

```bash
python -m flask --app mltracker clear-series
```

Konto administratora i jego tokeny pozostają bez zmian. W skryptach można pominąć interaktywne potwierdzenie, dodając `--yes`.

## Testy

```bash
python -m pytest
node zai-tests.mjs --app http://127.0.0.1:5000 --user admin --pass 'twoje-hasło' --stage E1
```

Druga komenda wymaga Node.js 20+. Testy bezpieczeństwa wymagające HTTPS mają sens dopiero po wdrożeniu.

## Model danych

```mermaid
erDiagram
    ADMINS ||--o{ ACCESS_TOKENS : posiada
    SERIES ||--o{ SENSORS : grupuje
    SERIES ||--o{ MEASUREMENTS : zawiera
    SENSORS o|--o{ MEASUREMENTS : wysyla

    ADMINS {
        int id PK
        string username UK
        text password_hash
    }
    ACCESS_TOKENS {
        int id PK
        string token_hash UK
        int admin_id FK
        datetime expires_at
    }
    SERIES {
        int id PK
        string name
        float min_value
        float max_value
        string color
        string icon
        string unit
    }
    SENSORS {
        int id PK
        int series_id FK
        string api_key_hash UK
        datetime last_measurement_at
    }
    MEASUREMENTS {
        int id PK
        int series_id FK
        int sensor_id FK
        float value
        datetime timestamp
    }
```

Usunięcie serii usuwa jej sensory i wyniki. Wyrejestrowanie pojedynczego sensora pozostawia pomiary, ustawiając w nich `sensor_id` na `NULL`. Indeks `(series_id, timestamp)` obsługuje główne zapytanie widoku.

## Note

Testy i fragmenty kodu były pisane wykorzystując do tego narzędzia AI, i.e. Codex od OpenAI.
