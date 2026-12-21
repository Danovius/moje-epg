import copy
import gzip
import io
import logging
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

# ------------------ KONFIGURACJA ------------------
EPG_URL = os.environ.get("EPG_URL", "https://epg.ovh/pltv.gz")
OUTPUT_SPARKLE = os.environ.get("OUTPUT_SPARKLE", "epg_sparkle.xml.gz")
OUTPUT_TIVIMATE = os.environ.get("OUTPUT_TIVIMATE", "epg_tivimate.xml.gz")

# Co ile godzin uruchamiać (8 lub 12). Domyślnie 8.
try:
    SCHEDULE_HOURS = int(os.environ.get("SCHEDULE_HOURS", "8"))
except ValueError:
    SCHEDULE_HOURS = 8
if SCHEDULE_HOURS not in (8, 12):
    SCHEDULE_HOURS = 8

# Limit czasu pobierania w sekundach (domyślnie 180 = 3 minuty)
DOWNLOAD_TIMEOUT = int(os.environ.get("DOWNLOAD_TIMEOUT", "180"))

# Minimalny zasięg EPG w dniach (ostrzeżenie, jeśli mniej)
MIN_EPG_DAYS = int(os.environ.get("MIN_EPG_DAYS", "2"))

RUN_ONCE = os.environ.get("RUN_ONCE", "").lower() in ("1", "true", "yes")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("epg")

ROMAN_MAP = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5,
    "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10,
    "XI": 11, "XII": 12, "XIII": 13, "XIV": 14, "XV": 15,
}


def sanitize_xml(xml_bytes):
    text = xml_bytes.decode("utf-8", errors="replace")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = re.sub(r"&(?!(?:amp|lt|gt|apos|quot|#\d+|#x[0-9a-fA-F]+);)", "&amp;", text)
    return text.encode("utf-8")


def clean_episode_prefix(text):
    if not text:
        return None
    cleaned = re.sub(
        r"^(?:S\d+\s*E\d+|\d+x\d+|Odcinek\s*\d+|Odc\.?\s*\d+|Ep\.?\s*\d+|E\d+)(?:/\d+)?\s*[:\-–]?\s*",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    ).strip()
    return cleaned if cleaned else None


def extract_se_from_text(text):
    if not text:
        return None, None

    m_se = re.search(r"\bS0*(\d+)\s*E0*(\d+)\b", text, re.IGNORECASE)
    if m_se:
        return int(m_se.group(1)), int(m_se.group(2))

    m_x = re.search(r"\b0*(\d{1,2})x0*(\d{1,3})\b", text, re.IGNORECASE)
    if m_x:
        return int(m_x.group(1)), int(m_x.group(2))

    season = None
    episode = None

    s_match = re.search(r"\b(?:Sezon|Seria)\s*0*(\d+)\b", text, re.IGNORECASE)
    if s_match:
        season = int(s_match.group(1))
    else:
        r_match = re.search(
            r"\b(?:Sezon|Seria)\s+(I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII|XIII|XIV|XV)\b",
            text,
            re.IGNORECASE,
        )
        if r_match:
            season = ROMAN_MAP.get(r_match.group(1).upper())

    e_match = re.search(r"\b(?:Odcinek|Odc\.?|Ep\.?|E)\s*0*(\d+)\b", text, re.IGNORECASE)
    if e_match:
        episode = int(e_match.group(1))

    return season, episode


def is_series_programme(programme, desc_text, has_separator):
    for cat in programme.findall("category"):
        if cat.text and "serial" in cat.text.lower():
            return True
    if desc_text and re.search(r"\bserial\b", desc_text, re.IGNORECASE):
        return True
    if has_separator:
        return True
    return False


def parse_programme(programme):
    title_el = programme.find("title")
    sub_el = programme.find("sub-title")
    desc_el = programme.find("desc")

    title_text = title_el.text.strip() if (title_el is not None and title_el.text) else ""
    sub_text = sub_el.text.strip() if (sub_el is not None and sub_el.text) else ""
    desc_text = desc_el.text.strip() if (desc_el is not None and desc_el.text) else ""

    season = None
    episode = None

    for ep in programme.findall("episode-num"):
        if ep.attrib.get("system") == "onscreen" and ep.text:
            s, e = extract_se_from_text(ep.text)
            if e is not None:
                season, episode = s, e
                break

    if episode is None:
        for field in (title_text, sub_text, desc_text):
            s, e = extract_se_from_text(field)
            if e is not None:
                season = s if s is not None else season
                episode = e
                break

    if episode is None:
        for field in (sub_text, desc_text):
            m_sky = re.search(r"\bserial[^.]*\.\s*0*(\d{1,3})\.\s*(?:rok\b|R:)", field, re.IGNORECASE)
            if m_sky:
                episode = int(m_sky.group(1))
                break

    series_title = title_text
    ep_title = clean_episode_prefix(sub_text)
    has_separator = False

    if ep_title and re.match(r"^serial\b.*\.\s*\d+\.\s*(?:rok\b|R:)", ep_title, re.IGNORECASE):
        ep_title = None

    m_split = re.match(r"^([^:–\-]+?)\s*(?::|\s+[\-–])\s+(.+)$", series_title)
    if m_split:
        cand_series = m_split.group(1).strip()
        cand_ep = clean_episode_prefix(m_split.group(2).strip())
        if len(cand_series) >= 2:
            has_separator = True
            series_title = cand_series
            if cand_ep and not ep_title:
                ep_title = cand_ep

    if not ep_title and desc_text:
        sub_match = re.search(
            r"\b(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+(?:/\d+)?\s*[\)\]]?\s*[:\-–]\s*([^\.\n]+)",
            desc_text,
            re.IGNORECASE,
        )
        if sub_match:
            candidate = sub_match.group(1).strip()
            if 2 < len(candidate) < 80:
                ep_title = candidate

    if episode is None and is_series_programme(programme, desc_text, has_separator):
        if ep_title:
            m_end_ep = re.match(r"^(.+?)\s+(\d{1,3})$", ep_title)
            if m_end_ep:
                ep_title = m_end_ep.group(1).strip()
                episode = int(m_end_ep.group(2))
            elif re.match(r"^\d{1,3}$", ep_title):
                episode = int(ep_title)
                ep_title = None
        else:
            m_end_title = re.match(r"^(.+?)\s+(\d{1,3})$", series_title)
            if m_end_title:
                series_title = m_end_title.group(1).strip()
                episode = int(m_end_title.group(2))

    return series_title, ep_title, season, episode


def parse_xmltv_time(value):
    """Parsuje datę XMLTV (np. '20261221120000 +0000') do datetime UTC."""
    if not value:
        return None
    value = value.strip()
    # Format: YYYYMMDDHHMMSS [+/-HHMM]
    m = re.match(r"^(\d{14})", value)
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1), "%Y%m%d%H%M%S")
        return dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def check_epg_coverage(root_el):
    """
    Sprawdza zakres czasowy EPG.
    Zwraca (min_start, max_start, liczba_programów).
    """
    min_start = None
    max_start = None
    count = 0

    for programme in root_el.findall("programme"):
        start_attr = programme.attrib.get("start")
        if not start_attr:
            continue
        dt = parse_xmltv_time(start_attr)
        if dt is None:
            continue
        count += 1
        if min_start is None or dt < min_start:
            min_start = dt
        if max_start is None or dt > max_start:
            max_start = dt

    return min_start, max_start, count


def log_epg_coverage(root_el):
    """Loguje zakres czasowy EPG i ostrzega, jeśli jest zbyt krótki."""
    min_start, max_start, count = check_epg_coverage(root_el)

    if count == 0:
        log.warning("EPG nie zawiera żadnych audycji z datą startu!")
        return

    now = datetime.now(timezone.utc)
    log.info(
        "Zakres EPG: %s → %s (%d audycji)",
        min_start.strftime("%Y-%m-%d %H:%M"),
        max_start.strftime("%Y-%m-%d %H:%M"),
        count,
    )

    days_forward = (max_start - now).days
    if max_start < now:
        log.warning(
            "EPG kończy się w przeszłości! Ostatnia audycja: %s (dziś: %s)",
            max_start.strftime("%Y-%m-%d %H:%M"),
            now.strftime("%Y-%m-%d %H:%M"),
        )
    elif days_forward < MIN_EPG_DAYS:
        log.warning(
            "EPG kończy się za %.1f dni (min. %d dni). Ostatnia audycja: %s",
            (max_start - now).total_seconds() / 86400,
            MIN_EPG_DAYS,
            max_start.strftime("%Y-%m-%d %H:%M"),
        )
    else:
        log.info(
            "EPG sięga %.1f dni w przód (OK, min. %d dni).",
            (max_start - now).total_seconds() / 86400,
            MIN_EPG_DAYS,
        )


def save_gz(root_el, filename):
    """Atomowy zapis gzip – najpierw do pliku tymczasowego."""
    buf = io.BytesIO()
    tree = ET.ElementTree(root_el)
    tree.write(buf, encoding="utf-8", xml_declaration=True)

    tmp_name = filename + ".tmp"
    with gzip.open(tmp_name, "wb") as f_out:
        f_out.write(buf.getvalue())
    os.replace(tmp_name, filename)

    log.info("Zapisano plik %s (%d B)", filename, os.path.getsize(filename))


def run_once():
    """Jedno pełne pobranie i przetworzenie EPG."""
    log.info("Pobieranie EPG z %s...", EPG_URL)
    req = urllib.request.Request(
        EPG_URL,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as response:
        total = int(response.headers.get("Content-Length", 0) or 0)
        log.info("Rozpoczęto pobieranie (%s B)...", total or "?")
        chunks = []
        downloaded = 0
        while True:
            chunk = response.read(65536)
            if not chunk:
                break
            chunks.append(chunk)
            downloaded += len(chunk)
            if total:
                pct = downloaded * 100 // total
                log.info("Pobrano %d/%d B (%d%%)", downloaded, total, pct)
            else:
                log.info("Pobrano %d B...", downloaded)
        raw_data = b"".join(chunks)
    log.info("Pobrano %d B.", len(raw_data))

    xml_data = gzip.decompress(raw_data) if raw_data[:2] == b"\x1f\x8b" else raw_data
    xml_data = sanitize_xml(xml_data)

    if b"<tv" not in xml_data[:2000]:
        raise ValueError("Pobrany plik nie jest poprawnym XMLTV (brak tagu <tv>) — sprawdź link EPG_URL!")

    log.info("Przetwarzanie XML...")
    root_sparkle = ET.fromstring(xml_data)

    # --- Sprawdzenie zakresu czasowego EPG ---
    log_epg_coverage(root_sparkle)
    # ----------------------------------------

    updated_count = 0

    for programme in root_sparkle.findall("programme"):
        title_el = programme.find("title")
        if title_el is None or not title_el.text:
            continue

        series_title, ep_title, season, episode = parse_programme(programme)

        if episode is not None:
            s_num = season if (season and season > 0) else 1
            e_num = episode if episode > 0 else 1
            ep_code = f"S{s_num:02d}E{e_num:02d}"

            if ep_title:
                title_el.text = f"{series_title} - {ep_title} - {ep_code}"
            else:
                title_el.text = f"{series_title} - {ep_code}"

            for old_ep in programme.findall("episode-num"):
                programme.remove(old_ep)

            ep_ns = ET.SubElement(programme, "episode-num", {"system": "xmltv_ns"})
            ep_ns.text = f"{s_num - 1}.{e_num - 1}."

            ep_on = ET.SubElement(programme, "episode-num", {"system": "onscreen"})
            ep_on.text = ep_code

            updated_count += 1

    log.info("Zaktualizowano metadane dla %d audycji.", updated_count)

    if updated_count == 0:
        raise ValueError("Nie znaleziono żadnych audycji do aktualizacji — przerwano zapis.")

    save_gz(root_sparkle, OUTPUT_SPARKLE)

    root_tivimate = copy.deepcopy(root_sparkle)
    for programme in root_tivimate.findall("programme"):
        for old_ep in programme.findall("episode-num"):
            programme.remove(old_ep)

    save_gz(root_tivimate, OUTPUT_TIVIMATE)


def main():
    if RUN_ONCE:
        log.info("Tryb jednorazowy (RUN_ONCE=1).")
        try:
            run_once()
            log.info("Zakończono jednorazowe uruchomienie.")
        except Exception as exc:
            log.exception("Błąd podczas jednorazowego uruchomienia: %s", exc)
            sys.exit(1)
        return

    interval_seconds = SCHEDULE_HOURS * 3600
    log.info("Uruchamiam harmonogram: co %d godzin (%d s).", SCHEDULE_HOURS, interval_seconds)

    while True:
        start = time.time()
        try:
            run_once()
            log.info("Cykl zakończony pomyślnie.")
        except Exception as exc:
            log.exception("Błąd w cyklu: %s", exc)

        elapsed = time.time() - start
        sleep_time = max(60, interval_seconds - elapsed)
        next_run = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + sleep_time))
        log.info("Następne uruchomienie za %.0f s (około %s).", sleep_time, next_run)

        try:
            time.sleep(sleep_time)
        except KeyboardInterrupt:
            log.info("Przerwano przez użytkownika (Ctrl+C).")
            break


if __name__ == "__main__":
    main()
