import gzip
import os
import re
import urllib.request
from lxml import etree as ET

EPG_URL = os.environ.get("EPG_URL", "https://epg.ovh")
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
  text = xml_bytes.decode("utf-8", errors="ignore")
  # Usuń deklarację <?xml ...?> z początku, żeby lxml nie mieszał kodowań
  text = re.sub(r"<\?xml[^>]+\?>", "", text, count=1)
  # Usuń niedozwolone w XML znaki sterujące
  text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
  # Napraw samotne znaki '&'
  text = re.sub(r"&(?!(?:amp|lt|gt|apos|quot|#\d+|#x[0-9a-fA-F]+);)", "&amp;", text)
  return text.encode("utf-8")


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
    if 2 < len(candidate) < 80:
      subtitle = candidate

  return season, episode, subtitle


def main():
  print("Pobieranie EPG z epg.ovh/pltv.gz...")
  req = urllib.request.Request(EPG_URL, headers={"User-Agent": "Mozilla/5.0"})
  with urllib.request.urlopen(req, timeout=60) as response:
    raw_data = response.read()

  xml_data = gzip.decompress(raw_data) if EPG_URL.endswith(".gz") else raw_data
  xml_data = sanitize_xml(xml_data)

  print("Przetwarzanie XML...")
  parser = ET.XMLParser(recover=True, huge_tree=True)
  root = ET.fromstring(xml_data, parser=parser)

  channels_count = len(root.findall("channel"))
  programmes = root.findall("programme")
  print(f"Wczytano kanałów: {channels_count}, audycji: {len(programmes)}")

  updated_count = 0

  for programme in programmes:
    desc_el = programme.find("desc")
    desc_text = desc_el.text if desc_el is not None else ""
    season, episode, subtitle = parse_episode_info(desc_text)

    if episode is not None:
      for old_ep in programme.findall("episode-num"):
        programme.remove(old_ep)

      s_num = season if (season and season > 0) else 1
      e_num = episode if episode > 0 else 1
      ep_code = f"S{s_num:02d}E{e_num:02d}"

      ep_ns = ET.SubElement(programme, "episode-num", {"system": "xmltv_ns"})
      ep_ns.text = f"{s_num - 1}.{e_num - 1}."

      ep_on = ET.SubElement(programme, "episode-num", {"system": "onscreen"})
      ep_on.text = ep_code

      old_sub = programme.find("sub-title")
      existing_sub = (
          old_sub.text.strip() if (old_sub is not None and old_sub.text) else ""
      )
      final_sub = subtitle or existing_sub

      if old_sub is not None:
        programme.remove(old_sub)

      sub_el = ET.SubElement(programme, "sub-title", {"lang": "pl"})
      if final_sub and not final_sub.upper().startswith(ep_code):
        sub_el.text = f"{ep_code} - {final_sub}"
      else:
        sub_el.text = final_sub if final_sub else ep_code

      updated_count += 1

  print(f"Zaktualizowano metadane dla {updated_count} audycji.")
  xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
  with gzip.open(OUTPUT_FILE, "wb") as f_out:
    f_out.write(xml_bytes)
  print("Zapisano plik:", OUTPUT_FILE)


if __name__ == "__main__":
  main()
