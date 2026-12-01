import gzip
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

EPG_URL = os.environ.get(
    "EPG_URL",
    "https://githubusercontent.com",
)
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


def parse_episode_info(desc_text, title_text=""):
  if not desc_text:
    return None, None, None

  season = None
  episode = None
  subtitle = None

  # 1. Szukanie sezonu (cyfry arabskie: Sezon 2, S02, Seria 2)
  s_match = re.search(
      r"(?:Sezon|Seria|S)\s*0*(\d+)", desc_text, re.IGNORECASE
  )
  if s_match:
    season = int(s_match.group(1))
  else:
    # Szukanie sezonu (cyfry rzymskie: Sezon II, Seria IV)
    r_match = re.search(
        r"(?:Sezon|Seria)\s+(I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII|XIII|XIV|XV)\b",
        desc_text,
        re.IGNORECASE,
    )
    if r_match:
      season = ROMAN_MAP.get(r_match.group(1).upper())

  # 2. Szukanie odcinka (np. odc. 5, odc. 5/12, Odcinek 5, E05)
  e_match = re.search(
      r"(?:Odcinek|Odc\.?|Ep\.?|E)\s*0*(\d+)", desc_text, re.IGNORECASE
  )
  if e_match:
    episode = int(e_match.group(1))

  # 3. Wyciąganie tytułu odcinka (formaty epg.ovh: po dwukropku, myślniku lub nawiasie)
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
  with urllib.request.urlopen(req) as response:
    raw_data = response.read()

  xml_data = gzip.decompress(raw_data) if EPG_URL.endswith(".gz") else raw_data

  print("Przetwarzanie XML...")
  root = ET.fromstring(xml_data)
  updated_count = 0

  for programme in root.findall("programme"):
    desc_el = programme.find("desc")
    title_el = programme.find("title")
    desc_text = desc_el.text if desc_el is not None else ""
    title_text = title_el.text if title_el is not None else ""

    season, episode, subtitle = parse_episode_info(desc_text, title_text)

    # Dodaj lub nadpisz <sub-title> (tytuł odcinka)
    if subtitle:
      old_sub = programme.find("sub-title")
      if old_sub is not None:
        programme.remove(old_sub)
      sub_el = ET.SubElement(programme, "sub-title", {"lang": "pl"})
      sub_el.text = subtitle

    # Jeśli znaleziono numer odcinka, wyczyść stare tagi i wstaw standard dla Sparkle TV
    if episode is not None:
      for old_ep in programme.findall("episode-num"):
        programme.remove(old_ep)

      s_num = season if (season and season > 0) else 1
      e_num = episode if episode > 0 else 1

      # Format xmltv_ns (indeksowany od 0)
      ep_ns = ET.SubElement(programme, "episode-num", {"system": "xmltv_ns"})
      ep_ns.text = f"{s_num - 1}.{e_num - 1}."

      # Format onscreen (S01E05 - wymagany do nazw plików DVR w Sparkle TV)
      ep_on = ET.SubElement(programme, "episode-num", {"system": "onscreen"})
      ep_on.text = f"S{s_num:02d}E{e_num:02d}"

      updated_count += 1

  print(f"Zaktualizowano metadane dla {updated_count} audycji.")
  xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
  with gzip.open(OUTPUT_FILE, "wb") as f_out:
    f_out.write(xml_bytes)
  print("Zapisano plik:", OUTPUT_FILE)


if __name__ == "__main__":
  main()
