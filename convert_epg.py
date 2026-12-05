import gzip
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

# Możesz użyć zarówno plar.xml (czyste tagi), jak i pltv.gz (pełna lista)
EPG_URL = os.environ.get("EPG_URL", "https://epg.ovh/pltv.gz")
OUTPUT_FILE = "epg_sparkle.xml.gz"

ROMAN_MAP = {
    "I": 1,
    "II": 2,
    "III": 3,
    "IV": 4,
    "V": 5,
    "VI": 6,
    "VII": 7,
    "VIII": 8,
    "IX": 9,
    "X": 10,
    "XI": 11,
    "XII": 12,
    "XIII": 13,
    "XIV": 14,
    "XV": 15,
}


def sanitize_xml(xml_bytes):
    text = xml_bytes.decode("utf-8", errors="replace")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = re.sub(
        r"&(?!(?:amp|lt|gt|apos|quot|#\d+|#x[0-9a-fA-F]+);)", "&amp;", text
    )
    return text.encode("utf-8")


def parse_from_onscreen(programme):
    """Odczytuje czysty tag <episode-num system='onscreen'> (np. z pliku plar.xml)."""
    for ep in programme.findall("episode-num"):
        if ep.attrib.get("system") == "onscreen" and ep.text:
            m = re.search(
                r"\bS0*(\d+)\s*E0*(\d+)\b", ep.text.strip(), re.IGNORECASE
            )
            if m:
                return int(m.group(1)), int(m.group(2))
            m_e = re.search(r"\bE0*(\d+)\b", ep.text.strip(), re.IGNORECASE)
            if m_e:
                return 1, int(m_e.group(1))
    return None, None


def parse_episode_info(desc_text):
    """Wyciąga sezon, odcinek i podtytuł z opisu <desc>, ignorując słowo 'serial' i rok 'R: 2002'."""
    if not desc_text:
        return None, None, None

    season = None
    episode = None
    subtitle = None

    # 1. Ścisły wzorzec S2E1 / S02E01 (nie myli się ze słowem 'serial' ani rokiem '2002')
    se_match = re.search(r"\bS0*(\d+)\s*E0*(\d+)\b", desc_text, re.IGNORECASE)
    if se_match:
        season = int(se_match.group(1))
        episode = int(se_match.group(2))
    else:
        # 2. Szukanie pełnych słów Sezon / Seria (granica słowa \b chroni przed 'serial')
        s_match = re.search(
            r"\b(?:Sezon|Seria)\s*0*(\d+)\b", desc_text, re.IGNORECASE
        )
        if s_match:
            season = int(s_match.group(1))
        else:
            r_match = re.search(
                r"\b(?:Sezon|Seria)\s+(I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII|XIII|XIV|XV)\b",
                desc_text,
                re.IGNORECASE,
            )
            if r_match:
                season = ROMAN_MAP.get(r_match.group(1).upper())

        # 3. Szukanie odcinka (Odc. 5, Odcinek 5, Ep. 5, E05)
        e_match = re.search(
            r"\b(?:Odcinek|Odc\.?|Ep\.?|E)\s*0*(\d+)\b",
            desc_text,
            re.IGNORECASE,
        )
        if e_match:
            episode = int(e_match.group(1))

    # 4. Wyciąganie tytułu odcinka po dwukropku lub myślniku
    sub_match = re.search(
        r"\b(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+(?:/\d+)?\s*[\)\]]?\s*[:\-–]\s*([^\.\n]+)",
        desc_text,
        re.IGNORECASE,
    )
    if sub_match:
        candidate = sub_match.group(1).strip()
        if 2 < len(candidate) < 80:
            subtitle = candidate

    return season, episode, subtitle


def main():
    print(f"Pobieranie EPG z {EPG_URL}...")
    req = urllib.request.Request(
        EPG_URL, headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        raw_data = response.read()

    if raw_data[:2] == b"\x1f\x8b":
        xml_data = gzip.decompress(raw_data)
    else:
        xml_data = raw_data

    xml_data = sanitize_xml(xml_data)

    print("Przetwarzanie XML...")
    root = ET.fromstring(xml_data)
    updated_count = 0

    for programme in root.findall("programme"):
        desc_el = programme.find("desc")
        desc_text = desc_el.text if desc_el is not None else ""

        # Najpierw sprawdzamy gotowy tag onscreen (z plar.xml), a jeśli go nie ma - parsujemy opis
        on_season, on_episode = parse_from_onscreen(programme)
        desc_season, desc_episode, subtitle = parse_episode_info(desc_text)

        season = on_season if on_season is not None else desc_season
        episode = on_episode if on_episode is not None else desc_episode

        # Jeśli istnieje już <sub-title> w źródle (np. w plar.xml), zachowujemy go
        existing_sub_el = programme.find("sub-title")
        if existing_sub_el is not None and existing_sub_el.text:
            subtitle = existing_sub_el.text.strip()

        if episode is not None:
            s_num = season if (season and season > 0) else 1
            e_num = episode if episode > 0 else 1
            ep_code = f"S{s_num:02d}E{e_num:02d}"

            # Czyścimy stare tagi episode-num i wstawiamy czysty zestaw pod Sparkle TV
            for old_ep in programme.findall("episode-num"):
                programme.remove(old_ep)

            ep_ns = ET.SubElement(
                programme, "episode-num", {"system": "xmltv_ns"}
            )
            ep_ns.text = f"{s_num - 1}.{e_num - 1}."

            ep_on = ET.SubElement(
                programme, "episode-num", {"system": "onscreen"}
            )
            ep_on.text = ep_code

            # Wstawiamy numer odcinka do <sub-title>, aby nagrywarka DVR Sparkle TV zapisała go w nazwie pliku
            if existing_sub_el is not None:
                programme.remove(existing_sub_el)

            sub_el = ET.SubElement(programme, "sub-title", {"lang": "pl"})
            if subtitle and not subtitle.startswith(ep_code):
                sub_el.text = f"{ep_code} - {subtitle}"
            elif subtitle:
                sub_el.text = subtitle
            else:
                sub_el.text = ep_code

            updated_count += 1

    print(f"Zaktualizowano metadane dla {updated_count} audycji.")
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    with gzip.open(OUTPUT_FILE, "wb") as f_out:
        f_out.write(xml_bytes)
    print("Zapisano plik:", OUTPUT_FILE)


if __name__ == "__main__":
    main()
