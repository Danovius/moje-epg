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
    text = re.sub(r"&(?!(?:amp|lt|gt|apos|quot|#\d+);)", "&amp;", text)
    return text.encode("utf-8")


def parse_episode_info(programme, desc_text):
    season = None
    episode = None
    subtitle = None

    for ep in programme.findall("episode-num"):
        if ep.attrib.get("system") == "onscreen" and ep.text:
            m = re.search(r"\bS0*(\d+)\s*E0*(\d+)\b", ep.text, re.I)
            if m:
                return int(m.group(1)), int(m.group(2)), None

    if desc_text:
        se_m = re.search(r"\bS0*(\d+)\s*E0*(\d+)\b", desc_text, re.I)
        if se_m:
            season = int(se_m.group(1))
            episode = int(se_m.group(2))
        else:
            s_m = re.search(r"\b(?:Sezon|Seria)\s*0*(\d+)\b", desc_text, re.I)
            if s_m:
                season = int(s_m.group(1))
            else:
                r_m = re.search(
                    r"\b(?:Sezon|Seria)\s+(I|II|III|IV|V|VI|VII|VIII|IX|X)\b",
                    desc_text,
                    re.I,
                )
                if r_m:
                    season = ROMAN_MAP.get(r_m.group(1).upper())

            e_m = re.search(
                r"\b(?:Odcinek|Odc\.?|Ep\.?|E)\s*0*(\d+)\b", desc_text, re.I
            )
            if e_m:
                episode = int(e_m.group(1))

        sub_m = re.search(
            r"\b(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+(?:/\d+)?\s*[:\-–]\s*([^\.\n]+)",
            desc_text,
            re.I,
        )
        if sub_m:
            cand = sub_m.group(1).strip()
            if 2 < len(cand) < 80:
                subtitle = cand

    return season, episode, subtitle


def main():
    req = urllib.request.Request(
        EPG_URL, headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        raw_data = resp.read()

    if raw_data[:2] == b"\x1f\x8b":
        xml_data = gzip.decompress(raw_data)
    else:
        xml_data = raw_data

    xml_data = sanitize_xml(xml_data)
    root = ET.fromstring(xml_data)

    for programme in root.findall("programme"):
        title_el = programme.find("title")
        desc_el = programme.find("desc")
        desc_text = desc_el.text if desc_el is not None else ""

        season, episode, desc_sub = parse_episode_info(programme, desc_text)

        old_sub = programme.find("sub-title")
        old_sub_txt = (
            old_sub.text.strip() if (old_sub is not None and old_sub.text) else None
        )
        final_sub = old_sub_txt if old_sub_txt else desc_sub

        if episode is not None:
            s_num = season if (season and season > 0) else 1
            e_num = episode if episode > 0 else 1
            ep_code = f"S{s_num:02d}E{e_num:02d}"

            if title_el is not None and title_el.text:
                if ep_code not in title_el.text:
                    title_el.text = f"{title_el.text.strip()} - {ep_code}"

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

            if final_sub:
                if old_sub is not None:
                    programme.remove(old_sub)
                sub_el = ET.SubElement(programme, "sub-title", {"lang": "pl"})
                sub_el.text = final_sub

    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    with gzip.open(OUTPUT_FILE, "wb") as f_out:
        f_out.write(xml_bytes)


if __name__ == "__main__":
    main()
