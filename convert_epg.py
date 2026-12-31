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
EPG_URL_PLTV = os.environ.get("EPG_URL_PLTV", "https://epg.ovh/pltv.gz")
EPG_URL_PLAR = os.environ.get("EPG_URL_PLAR", "https://epg.ovh/plar.gz")
OUTPUT_SPARKLE = os.environ.get("OUTPUT_SPARKLE", "epg_sparkle.xml.gz")
OUTPUT_TIVIMATE = os.environ.get("OUTPUT_TIVIMATE", "epg_tivimate.xml.gz")

try:
    SCHEDULE_HOURS = int(os.environ.get("SCHEDULE_HOURS", "8"))
except ValueError:
    SCHEDULE_HOURS = 8
if SCHEDULE_HOURS not in (8, 12):
    SCHEDULE_HOURS = 8

DOWNLOAD_TIMEOUT = int(os.environ.get("DOWNLOAD_TIMEOUT", "180"))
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
    if not value:
        return None
    value = value.strip()
    m = re.match(r"^(\d{14})", value)
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1), "%Y%m%d%H%M%S")
        return dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def check_epg_coverage(root_el):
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


def log_epg_coverage(root_el, label="EPG"):
    min_start, max_start, count = check_epg_coverage(root_el)

    if count == 0:
        log.warning("%s nie zawiera żadnych audycji z datą startu!", label)
        return

    now = datetime.now(timezone.utc)
    log.info(
        "%s: %s → %s (%d audycji)",
        label,
        min_start.strftime("%Y-%m-%d %H:%M"),
        max_start.strftime("%Y-%m-%d %H:%M"),
        count,
    )

    days_forward = (max_start - now).total_seconds() / 86400
    if max_start < now:
        log.warning("%s kończy się w przeszłości! Ostatnia audycja: %s", label, max_start)
    elif days_forward < MIN_EPG_DAYS:
        log.warning("%s kończy się za %.1f dni (min. %d dni).", label, days_forward, MIN_EPG_DAYS)
    else:
        log.info("%s sięga %.1f dni w przód (OK, min. %d dni).", label, days_forward, MIN_EPG_DAYS)


def save_gz(root_el, filename):
    buf = io.BytesIO()
    tree = ET.ElementTree(root_el)
    tree.write(buf, encoding="utf-8", xml_declaration=True)

    tmp_name = filename + ".tmp"
    with gzip.open(tmp_name, "wb") as f_out:
        f_out.write(buf.getvalue())
    os.replace(tmp_name, filename)

    log.info("Zapisano plik %s (%d B)", filename, os.path.getsize(filename))


def load_xml_from_source(url):
    if url.startswith("file://"):
        local_path = url[len("file://"):]
        log.info("Wczytywanie lokalnego pliku %s...", local_path)
        with open(local_path, "rb") as f_in:
            raw_data = f_in.read()
        log.info("Wczytano %d B z %s.", len(raw_data), local_path)
    else:
        log.info("Pobieranie EPG z %s...", url)
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "*/*",
            },
        )
        with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as response:
            raw_data = response.read()
        log.info("Pobrano %d B z %s.", len(raw_data), url)

    xml_data = gzip.decompress(raw_data) if raw_data[:2] == b"\x1f\x8b" else raw_data
    xml_data = sanitize_xml(xml_data)

    if b"<tv" not in xml_data[:2000]:
        raise ValueError(f"Plik z {url} nie jest poprawnym XMLTV (brak tagu <tv>)")

    return ET.fromstring(xml_data)


def build_episode_title_map(root_el):
    ep_map = {}
    for programme in root_el.findall("programme"):
        title_el = programme.find("title")
        if title_el is None or not title_el.text:
            continue
        series_title, ep_title, season, episode = parse_programme(programme)
        if episode is None or not ep_title:
            continue
        s_num = season if (season and season > 0) else 1
        key = (series_title.strip().lower(), s_num, episode)
        if key not in ep_map:
            ep_map[key] = ep_title
    return ep_map


def apply_updates(root_el, title_map):
    updated_count = 0
    filled_count = 0

    for programme in root_el.findall("programme"):
        title_el = programme.find("title")
        if title_el is None or not title_el.text:
            continue

        series_title, ep_title, season, episode = parse_programme(programme)

        if episode is not None:
            s_num = season if (season and season > 0) else 1
            e_num = episode if episode > 0 else 1
            ep_code = f"S{s_num:02d}E{e_num:02d}"

            if not ep_title:
                key = (series_title.strip().lower(), s_num, e_num)
                if key in title_map:
                    ep_title = title_map[key]
                    filled_count += 1

            if ep_title:
                title_el.text = f"{series_title} - {ep_title} - {ep_code}"
            else:
                title_el.text = f"{series_title} - {ep_code}"

            for old_ep in programme.findall("episode-num"):
                programme.remove(old_ep)

            updated_count += 1

    return updated_count, filled_count


def run_once():
    # 1. Wczytaj pltv i plar
    log.info("=== Wczytywanie pltv ===")
    root_pltv = load_xml_from_source(EPG_URL_PLTV)
    log_epg_coverage(root_pltv, "PLTV")

    log.info("=== Wczytywanie plar ===")
    root_plar = load_xml_from_source(EPG_URL_PLAR)
    log_epg_coverage(root_plar, "PLAR")

    # 2. Zbuduj mapę tytułów z obu źródeł (plar ma pierwszeństwo, potem pltv)
    title_map = {}
    map_plar = build_episode_title_map(root_plar)
    map_pltv = build_episode_title_map(root_pltv)
    title_map.update(map_pltv)
    title_map.update(map_plar)
    log.info("Mapa tytułów: plar=%d, pltv=%d, razem=%d", len(map_plar), len(map_pltv), len(title_map))

    # 3. Zaktualizuj pltv (baza dla obu aplikacji)
    log.info("=== Aktualizacja pltv ===")
    updated, filled = apply_updates(root_pltv, title_map)
    log.info("PLTV: zaktualizowano %d audycji, uzupełniono %d tytułów.", updated, filled)

    if updated == 0:
        raise ValueError("Nie znaleziono żadnych audycji do aktualizacji w pltv — przerwano zapis.")

    # 4. Zapisz Sparkle (z episode-num)
    save_gz(root_pltv, OUTPUT_SPARKLE)

    # 5. Zrób TiviMate (bez episode-num)
    root_tivimate = copy.deepcopy(root_pltv)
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
