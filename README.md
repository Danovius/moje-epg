# mojeepg
# Automatyczny konwerter EPG dla Sparkle TV, TiviMate i SimpleTV

Projekt pobiera codziennie plik przewodnika TV (XMLTV), oczyszcza go ze zbędnych dopisków i formatuje tytuły audycji tak, aby odtwarzacze IPTV (szczególnie nagrywarka DVR w **Sparkle TV**) wyświetlały oraz zapisywały pliki z numerami sezonów i odcinków.

---

## 🔗 Najważniejsze linki

* **Bezpośredni link do wygenerowanego EPG (GitHub Raw):**  
  `https://github.com`
* **Skrócony link do wpisania w Sparkle TV / TiviMate:**  
  *(Wpisz tutaj swój skrócony adres `https://tinyurl.com...`)*
* **Panel automatyzacji (GitHub Actions):**  
  `https://github.com`

---

## ⚙️ Jak działa formatowanie tytułów i nagrań DVR?

Skrypt `convert_epg.py` analizuje tytuły, podtytuły oraz opisy programów i układa je w jednolitym standardzie:

* **Seriale wielosezonowe** (gdy wykryto numer sezonu i odcinka, np. Sezon 1, Odcinek 5):  
  `Tytuł serialu - 0105 - Tytuł odcinka`
* **Seriale jednosezonowe** (gdy w opisie jest tylko numer odcinka, np. `Ep045`):  
  `Tytuł serialu - 45 - Tytuł odcinka` (lub `05` dla odcinków 1–9)
* **Czyszczenie duplikatów:**  
  Skrypt usuwa stare oznaczenia odcinków z tytułu i opisu źródłowego oraz zbędne tagi `<sub-title>` i `<episode-num>`, dzięki czemu na ekranie nie pojawiają się podwójne numery, a nagrania DVR w Sparkle TV zawsze zachowują pełną nazwę.

---

## 🔄 Harmonogram i ręczna aktualizacja

* **Automatyczna aktualizacja:** Uruchamia się codziennie o godzinie **03:30 UTC** (ok. **04:30 / 05:30 czasu polskiego**) poprzez GitHub Actions (`.github/workflows/update.yml`).
* **Ręczne wymuszenie aktualizacji na GitHubie:**  
  1. Wejdź w zakładkę **Actions** → **Aktualizacja EPG dla Sparkle TV**.  
  2. Kliknij **Run workflow** → **Run workflow** (odczekaj ok. 20 sekund do pojawienia się zielonego znacznika).
* **Odświeżenie w Sparkle TV:**  
  Wejdź w **Ustawienia → Źródła → Wyczyść pamięć podręczną EPG** (opcjonalnie) → **Aktualizuj**.

---

## 🛠️ Jak zmienić źródłowy link EPG (np. po dodaniu nowych kanałów)?

1. Otwórz plik `convert_epg.py` w repozytorium i kliknij ikonę edycji (ołówek).
2. W **7. linijce** (`EPG_URL = os.environ.get("EPG_URL", "...")`) podmień adres URL na nowy link `.xml.gz`.
3. Zapisz zmiany (**Commit changes...**) i uruchom zadanie w zakładce **Actions**. Link TinyURL w aplikacjach na telewizorze pozostaje bez zmian.

---

## 💡 Wskazówka: Połączenie hybrydowe w Sparkle TV / TiviMate

Aby mieć pełne korzyści z obu źródeł (idealne nazwy nagrań DVR + ogromna baza kanałów niszowych i zagranicznych):
1. Jako **Źródło EPG nr 1 (główne)** ustaw swój skrócony link **https://tinyurl.com/y3fc2h5d** (z tego repozytorium).
2. Jako **Źródło EPG nr 2 (zapasowe)** możesz dopisać bezpośrednio w aplikacji `https://epg.ovh` — uzupełni ono ramówkę dla kanałów, których nie ma w pierwszym pliku.
