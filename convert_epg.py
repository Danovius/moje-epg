import gzip
import os
import re
import urllib.request
from lxml import etree as ET

EPG_URL = os.environ.get("EPG_URL", "TUTAJ_WKLEJ_LINK_Z_POLISHTEAM")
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


def parse_episode_info(desc_text):
  if not desc_text:
    return None, None, None

  season = None
  episode = None
  subtitle = None

  s_match = re.search(
      r"(?:Sezon|Seria|S)\s*0*(\d+)", desc_text, re.IGNORECASE
  )
  if s_match:
    season = int(s_match.group(1))
  else:
    r_match = re.search(
        r"(?:Sezon|Seria)\s+(I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII|XIII|XIV|XV)\b",
        desc_text,
        re.IGNORECASE,
    )
    if r_match:
      season = ROMAN_MAP.get(r_match.group(1).upper())

  e_match = re.search(
      r"(?:Odcinek|Odc\.?|Ep\.?|E)\s*0*(\d+)", desc_text, re.IGNORECASE
  )
  if e_match:
    episode = int(e_match.group(1))

  sub_match = re.search(
      r"(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+(?:/\d+)?\s*[\)\]]?\s*[:\-–]\s*([^\.\n\(]+)",
      desc_text,
      re.IGNORECASE,
  )
  if sub_match:
    candidate = sub_match.group(1).strip()
    if len(candidate) in range(3, 80):
      subtitle = candidate

  return season, episode, subtitle


def main():
  print("Pobieranie EPG...")
  req = urllib.request.Request(EPG_URL, headers={"User-Agent": "Mozilla/5.0"})
  with urllib.request.urlopen(req, timeout=60) as response:
    raw_data = response.read()

  xml_data = gzip.decompress(raw_data) if EPG_URL.endswith(".gz") else raw_data
  parser = ET.XMLParser(recover=True, huge_tree=True)
  root = ET.fromstring(xml_data, parser=parser)

  updated_count = 0

  for programme in root.findall("programme"):
    title_el = programme.find("title")
    desc_el = programme.find("desc")
    old_sub = programme.find("sub-title")

    if title_el is None or not title_el.text:
      continue

    base_title = title_el.text.strip()
    desc_text = desc_el.text if desc_el is not None else ""
    existing_sub = (
        old_sub.text.strip() if (old_sub is not None and old_sub.text) else ""
    )

    season, episode, subtitle = parse_episode_info(desc_text)
    final_sub = subtitle or existing_sub

    if episode is not None:
      for old_ep in programme.findall("episode-num"):
        programme.remove(old_ep)

      s_num = max(1, season) if season else 1
      e_num = max(1, episode)

      # Tagi XMLTV dla przewodnika EPG i filtrów DVR
      ep_ns = ET.SubElement(programme, "episode-num", {"system": "xmltv_ns"})
      ep_ns.text = f"{s_num - 1}.{e_num - 1}.0/1"

      ep_on = ET.SubElement(programme, "episode-num", {"system": "onscreen"})
      ep_on.text = f"S{s_num:02d}E{e_num:02d}"

      # Kod 4-cyfrowy: 0203 dla Sezon 2 Odcinek 3 (lub 0015 gdy brak sezonu w opisie)
      s_code = f"{season:02d}" if season else "00"
      e_code = f"{e_num:02d}"
      code_4 = f"{s_code}{e_code}"

      # Format: "Tytuł serialu - 0203 - Tytuł odcinka" lub "Tytuł serialu - 0203"
      if f" - {code_4}" not in base_title:
        if final_sub:
          title_el.text = f"{base_title} - {code_4} - {final_sub}"
        else:
          title_el.text = f"{base_title} - {code_4}"

      updated_count += 1

  print(f"Zaktualizowano metadane dla {updated_count} audycji.")
  xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
  with gzip.open(OUTPUT_FILE, "wb") as f_out:
    f_out.write(xml_bytes)
  print("Zapisano plik:", OUTPUT_FILE)


if __name__ == "__main__":
  main()
