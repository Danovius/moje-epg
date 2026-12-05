import gzip
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

EPG_URL = os.environ.get("EPG_URL", "https://epg.ovh/plar.gz")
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


def parse_episode_info(programme, desc_text):
    season = None
    episode = None
    subtitle = None

    # 1. Najpierw czytamy gotowy tag <episode-num system="onscreen"> z epg.ovh (np. S2E1)
    for ep in programme.findall("episode-num"):
        if ep.attrib.get("system") == "onscreen" and ep.text:
            m = re.search(
                r"\bS0*(\d+)\s*E0*(\d+)\b", ep.text.strip(), re.IGNORECASE
            )
            if m:
                season = int(m.group(1))
                episode = int(m.group(2))
                break

    # 2. Jeśli brak onscreen, szukamy w opisie <desc> (ignorując słowo 'serial' i rok '2002')
    if episode is None and desc_text:
        se_match = re.search(
            r"\bS0*(\d+)\s*E0*(\d+)\b", desc_text, re.IGNORECASE
        )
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

    # 3. Wyciąganie tytułu odcinka z opisu (gdy nie ma go w <sub-title>)
    if desc_text:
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

    xml_data = (
        gzip.decompress(raw_data) if raw_data[:2] == b"\x1f\x8b" else raw_data
    )
    xml_data = sanitize_xml(xml_data)

    print("Przetwarzanie XML...")
    root = ET.fromstring(xml_data)
    updated_count = 0

    for programme in root.findall("programme"):
        desc_el = programme.find("desc")
        desc_text = desc_el.text if desc_el is not None else ""

        season, episode, desc_subtitle = parse_episode_info(
            programme, desc_text
        )

        # Sprawdzamy, czy w pliku źródłowym (plar.xml) istnieje już <sub-title> z tytułem odcinka
        old_sub = programme.find("sub-title")
        existing_sub_text = (
            old_sub.text.strip()
            if (old_sub is not None and old_sub.text)
            else None
        )
        final_subtitle = (
            existing_sub_text if existing_sub_text else desc_subtitle
        )

        if episode is not None:
            s_num = season if (season and season > 0) else 1
            e_num = episode if episode > 0 else 1
            ep_code = f"S{s_num:02d}E{e_num:02d}"

            # Zapisujemy oba tagi <episode-num> (zostawiamy jak w działającym skrypcie z PDF)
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

            # Wstawiamy numer odcinka do <sub-title>, dzięki czemu Sparkle TV zapisze w nazwie pliku:
            # Tytuł serialu - S02E01 - Tytuł odcinka (lub Tytuł serialu - S02E01)
            if old_sub is not None:
                programme.remove(old_sub)

            sub_el = ET.SubElement(programme, "sub-title", {"lang": "pl"})
            if final_subtitle:
                # Jeśli przypadkiem tytuł odcinka zaczynał się od S2E1, czyścimy dubel
                clean_sub = re.sub(
                    r"^S\d+\s*E\d+\s*[:\-–]?\s*",
                    "",
                    final_subtitle,
                    flags=re.IGNORECASE,
                ).strip()
                if clean_sub:
                    sub_el.text = f"{ep_code} - {clean_sub}"
                else:
                    sub_el.text = ep_code
            else:
                sub_el.text = ep_code

            updated_count += 1
        elif final_subtitle:
            if old_sub is None:
                sub_el = ET.SubElement(programme, "sub-title", {"lang": "pl"})
                sub_el.text = final_subtitle

    print(f"Zaktualizowano metadane dla {updated_count} audycji.")
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    with gzip.open(OUTPUT_FILE, "wb") as f_out:
        f_out.write(xml_bytes)
    print("Zapisano plik:", OUTPUT_FILE)


if __name__ == "__main__":
    main()
