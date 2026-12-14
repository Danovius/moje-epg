import gzip
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

# Wklej pełny link do pliku EPG (np. https://epg.ovh)
EPG_URL = os.environ.get("EPG_URL", "https://epg.ovh/pltv.gz")
OUTPUT_FILE = "epg_sparkle.xml.gz"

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
    """Usuwa z tekstu stare oznaczenia odcinka (np. 'S1E3 - ', 'Odc. 3: '), żeby nie było dubli."""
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
    """Wyciąga (sezon, odcinek) z dowolnego pola tekstowego."""
    if not text:
        return None, None

    # 1. Wzorzec S2E1 / S02E01 / S2 E1
    m_se = re.search(r"\bS0*(\d+)\s*E0*(\d+)\b", text, re.IGNORECASE)
    if m_se:
        return int(m_se.group(1)), int(m_se.group(2))

    # 2. Wzorzec 2x01 / 02x01
    m_x = re.search(r"\b0*(\d{1,2})x0*(\d{1,3})\b", text, re.IGNORECASE)
    if m_x:
        return int(m_x.group(1)), int(m_x.group(2))

    season = None
    episode = None

    # 3. Sezon cyframi arabskimi (Sezon 2, Seria 2)
    s_match = re.search(r"\b(?:Sezon|Seria)\s*0*(\d+)\b", text, re.IGNORECASE)
    if s_match:
        season = int(s_match.group(1))
    else:
        # 4. Sezon cyframi rzymskimi (Sezon II, Seria IV)
        r_match = re.search(
            r"\b(?:Sezon|Seria)\s+(I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII|XIII|XIV|XV)\b",
            text,
            re.IGNORECASE,
        )
        if r_match:
            season = ROMAN_MAP.get(r_match.group(1).upper())

    # 5. Numer odcinka (Odc. 5, Odcinek 5, Ep. 5, E05, odc. 5/12)
    e_match = re.search(r"\b(?:Odcinek|Odc\.?|Ep\.?|E)\s*0*(\d+)\b", text, re.IGNORECASE)
    if e_match:
        episode = int(e_match.group(1))

    return season, episode

def parse_programme(programme):
    title_el = programme.find("title")
    sub_el = programme.find("sub-title")
    desc_el = programme.find("desc")

    title_text = title_el.text.strip() if (title_el is not None and title_el.text) else ""
    sub_text = sub_el.text.strip() if (sub_el is not None and sub_el.text) else ""
    desc_text = desc_el.text.strip() if (desc_el is not None and desc_el.text) else ""

    season = None
    episode = None

    # Krok 1: Szukamy w tagu <episode-num system="onscreen">
    for ep in programme.findall("episode-num"):
        if ep.attrib.get("system") == "onscreen" and ep.text:
            s, e = extract_se_from_text(ep.text)
            if e is not None:
                season, episode = s, e
                break

    # Krok 2: Jeśli brak w onscreen, szukamy w <title>, <sub-title> oraz <desc>
    if episode is None:
        for field in (title_text, sub_text, desc_text):
            s, e = extract_se_from_text(field)
            if e is not None:
                season = s if s is not None else season
                episode = e
                break

    # Krok 3: Ustalenie czystego tytułu serialu i czystego tytułu odcinka
    series_title = title_text
    ep_title = clean_episode_prefix(sub_text)

    # Jeśli w <title> jest sklejony tytuł serialu i odcinka (np. "Detektyw Foyle: Lekcja")
    m_split = re.match(r"^([^:–\-]+?)\s*(?::|\s+[\-–])\s+(.+)$", series_title)
    if m_split:
        cand_series = m_split.group(1).strip()
        cand_ep = clean_episode_prefix(m_split.group(2).strip())
        if len(cand_series) >= 2:
            series_title = cand_series
            if cand_ep and not ep_title:
                ep_title = cand_ep

    # Jeśli nadal nie ma tytułu odcinka, próbujemy wyciągnąć go z opisu <desc> (np. "Odc. 5: Powrót.")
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

    return series_title, ep_title, season, episode

def main():
    print(f"Pobieranie EPG z {EPG_URL}...")
    req = urllib.request.Request(
        EPG_URL,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        raw_data = response.read()

    xml_data = gzip.decompress(raw_data) if raw_data[:2] == b"\x1f\x8b" else raw_data
    xml_data = sanitize_xml(xml_data)

    print("Przetwarzanie XML...")
    root = ET.fromstring(xml_data)
    updated_count = 0

    for programme in root.findall("programme"):
        title_el = programme.find("title")
        if title_el is None or not title_el.text:
            continue

        series_title, ep_title, season, episode = parse_programme(programme)

        if episode is not None:
            s_num = season if (season and season > 0) else 1
            e_num = episode if episode > 0 else 1
            ep_code = f"S{s_num:02d}E{e_num:02d}"

            # Budujemy dokładnie taki <title>, jakiego oczekujesz:
            # Tytuł serialu - Tytuł odcinka - S01E03 (lub Tytuł serialu - S01E03, gdy brak tytułu odcinka)
            if ep_title:
                title_el.text = f"{series_title} - {ep_title} - {ep_code}"
            else:
                title_el.text = f"{series_title} - {ep_code}"

            # Ujednolicamy tagi <episode-num> (bez duplikatów)
            for old_ep in programme.findall("episode-num"):
                programme.remove(old_ep)

            ep_ns = ET.SubElement(programme, "episode-num", {"system": "xmltv_ns"})
            ep_ns.text = f"{s_num - 1}.{e_num - 1}."

            ep_on = ET.SubElement(programme, "episode-num", {"system": "onscreen"})
            ep_on.text = ep_code

            updated_count += 1

    print(f"Zaktualizowano metadane dla {updated_count} audycji.")
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    with gzip.open(OUTPUT_FILE, "wb") as f_out:
        f_out.write(xml_bytes)
    print("Zapisano plik:", OUTPUT_FILE)

if __name__ == "__main__":
    main()
