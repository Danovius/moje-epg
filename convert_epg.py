import gzip
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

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
    if not desc_text:
        return None, None, None

    season = None
    episode = None
    subtitle = None

    se_match = re.search(r"\bS0*(\d+)\s*E0*(\d+)\b", desc_text, re.IGNORECASE)
    if se_match:
        season = int(se_match.group(1))
        episode = int(se_match.group(2))
    else:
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

        e_match = re.search(
            r"\b(?:Odcinek|Odc\.?|Ep\.?|E)\s*0*(\d+)\b",
            desc_text,
            re.IGNORECASE,
        )
        if e_match:
            episode = int(e_match.group(1))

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


def clean_existing_subtitle(text):
    if not text:
        return None
    cleaned = re.sub(
        r"^(?:S\d+\s*E\d+|Odcinek\s*\d+|Odc\.?\s*\d+|Ep\.?\s*\d+|E\d+)(?:/\d+)?\s*[:\-–]?\s*",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    ).strip()
    return cleaned if cleaned else None


def split_title_and_episode(title_text):
    """
    Jeśli w <title> jest sklejony tytuł serialu i odcinka (np. 'Detektyw Foyle: Lekcja'),
    rozdziela je na ('Detektyw Foyle', 'Lekcja').
    """
    if not title_text:
        return title_text, None

    # Szukamy podziału po ': ' lub ' - ' (pomijamy sytuacje, gdy po dwukropku jest sam numer odcinka)
    m = re.match(r"^([^:–\-]+?)\s*(?::|\s+[\-–])\s+(.+)$", title_text.strip())
    if m:
        series_name = m.group(1).strip()
        ep_part = clean_existing_subtitle(m.group(2).strip())
        if len(series_name) >= 2 and ep_part:
            return series_name, ep_part

    return title_text.strip(), None


def main():
    print(f"Pobieranie EPG z {EPG_URL}...")
    req = urllib.request.Request(
        EPG_URL, headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        raw_data = response.read()

    xml_data = (
        gzip.decompress(raw_data) if raw_data[:2] == b"\x1f\x8b" else raw_data
    )
    xml_data = sanitize_xml(xml_data)

    print("Przetwarzanie XML...")
    root = ET.fromstring(xml_data)
    updated_count = 0

    for programme in root.findall("programme"):
        title_el = programme.find("title")
        desc_el = programme.find("desc")
        desc_text = desc_el.text if desc_el is not None else ""

        on_season, on_episode = parse_from_onscreen(programme)
        desc_season, desc_episode, desc_subtitle = parse_episode_info(desc_text)

        season = on_season if on_season is not None else desc_season
        episode = on_episode if on_episode is not None else desc_episode

        # Ustalamy tytuł odcinka (kolejno: z istniejącego <sub-title>, z <title> po dwukropku, lub z opisu <desc>)
        subtitle = desc_subtitle
        existing_sub_el = programme.find("sub-title")
        if existing_sub_el is not None and existing_sub_el.text:
            cleaned_sub = clean_existing_subtitle(existing_sub_el.text)
            if cleaned_sub:
                subtitle = cleaned_sub

        if episode is not None:
            s_num = season if (season and season > 0) else 1
            e_num = episode if episode > 0 else 1
            ep_code = f"S{s_num:02d}E{e_num:02d}"

            # Jeśli tytuł odcinka był sklejony wewnątrz <title>, wydzielamy go do <sub-title>
            if title_el is not None and title_el.text:
                clean_series, title_ep = split_title_and_episode(title_el.text)
                if title_ep:
                    title_el.text = clean_series
                    if not subtitle:
                        subtitle = title_ep

            # Usuwamy <episode-num>, żeby Sparkle TV nie dublował numeracji w podtytule
            for old_ep in programme.findall("episode-num"):
                programme.remove(old_ep)

            if existing_sub_el is not None:
                programme.remove(existing_sub_el)

            # Tworzymy <sub-title> w formacie: S01E03 - Tytuł odcinka (lub samo S01E03)
            sub_el = ET.SubElement(programme, "sub-title", {"lang": "pl"})
            if subtitle:
                sub_el.text = f"{ep_code} - {subtitle}"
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
