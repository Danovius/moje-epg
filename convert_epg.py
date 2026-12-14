import copy
import gzip
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

# Adres źródłowy pliku EPG z epg.ovh (np. https://epg.ovh lub https://epg.ovh)
EPG_URL = os.environ.get("EPG_URL", "https://epg.ovh/pltv.gz")
OUTPUT_SPARKLE = "epg_sparkle.xml.gz"
OUTPUT_TIVIMATE = "epg_tivimate.xml.gz"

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

    series_title = title_text
    ep_title = clean_episode_prefix(sub_text)
    has_separator = False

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

import io

def save_gz(root_el, filename):
    buf = io.BytesIO()
    tree = ET.ElementTree(root_el)
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    with gzip.open(filename, "wb") as f_out:
        f_out.write(buf.getvalue())
    print("Zapisano poprawny plik XMLTV:", filename)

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

    if len(raw_data) < 10000:
        raise ValueError(f"Pobrany plik jest za mały ({len(raw_data)} B) — prawdopodobnie zły link EPG_URL lub blokada serwera.")

    xml_data = gzip.decompress(raw_data) if raw_data[:2] == b"\x1f\x8b" else raw_data
    xml_data = sanitize_xml(xml_data)

    print("Przetwarzanie XML...")
    root_sparkle = ET.fromstring(xml_data)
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

    print(f"Zaktualizowano metadane dla {updated_count} audycji.")

    if updated_count == 0:
        raise ValueError("Nie znaleziono żadnych audycji w pliku XML — przerwano, aby nie zapisać pustego pliku.")

    save_gz(root_sparkle, OUTPUT_SPARKLE)

    root_tivimate = copy.deepcopy(root_sparkle)
    for programme in root_tivimate.findall("programme"):
        for old_ep in programme.findall("episode-num"):
            programme.remove(old_ep)

    save_gz(root_tivimate, OUTPUT_TIVIMATE)

if __name__ == "__main__":
    main()
