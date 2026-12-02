import gzip
import os
import re
import urllib.request
from lxml import etree as ET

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


def extract_season_and_episode(text):
  if not text:
    return None, None

  season = None
  episode = None

  s_match = re.search(r"(?:Sezon|Seria|S)\s*0*(\d+)", text, re.IGNORECASE)
  if s_match:
    season = int(s_match.group(1))
  else:
    r_match = re.search(
        r"(?:Sezon|Seria)\s+(I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII|XIII|XIV|XV)\b",
        text,
        re.IGNORECASE,
    )
    if r_match:
      season = ROMAN_MAP.get(r_match.group(1).upper())

  e_match = re.search(
      r"(?:Odcinek|Odc\.?|Ep\.?|E)\s*0*(\d+)", text, re.IGNORECASE
  )
  if e_match:
    episode = int(e_match.group(1))

  return season, episode


def extract_subtitle_from_desc(desc_text):
  if not desc_text:
    return None
  sub_match = re.search(
      r"(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+(?:/\d+)?\s*[\)\]]?\s*[:\-–]\s*([^\.\n\(]+)",
      desc_text,
      re.IGNORECASE,
  )
  if sub_match:
    candidate = sub_match.group(1).strip()
    if len(candidate) in range(3, 80):
      return candidate
  return None


def is_technical_episode_label(text):
  if not text:
    return True
  cleaned = re.sub(
      r"^(?:Sezon|Seria|S|Odcinek|Odc\.?|Ep\.?|E|\d+|[\s\.,\-–:/\(\)])+$",
      "",
      text.strip(),
      flags=re.IGNORECASE,
  )
  return len(cleaned) == 0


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
    sub_el = programme.find("sub-title")

    if title_el is None or not title_el.text:
      continue

    raw_title = title_el.text.strip()
    desc_text = desc_el.text if desc_el is not None else ""
    raw_sub = sub_el.text.strip() if (sub_el is not None and sub_el.text) else ""

    s_sub, e_sub = extract_season_and_episode(raw_sub)
    s_desc, e_desc = extract_season_and_episode(desc_text)

    season = s_sub if s_sub is not None else s_desc
    episode = e_sub if e_sub is not None else e_desc

    # Wyczyść <sub-title> i <episode-num>, aby Sparkle TV nie wyświetlał podwójnych numerów
    if sub_el is not None:
      programme.remove(sub_el)
    for old_ep in programme.findall("episode-num"):
      programme.remove(old_ep)

    if episode is not None:
      e_num = max(1, episode)

      # Ustal tytuł serialu oraz tytuł odcinka (nawet jeśli PolishTeam skleił je w <title> myślnikiem)
      series_name = raw_title
      ep_title = None

      if raw_sub and not is_technical_episode_label(raw_sub):
        cleaned_sub = re.sub(
            r"^(?:(?:Sezon|Seria|S)\s*\d+\s*[\s,\-–:/]*)?(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+\s*[\s,\-–:/]*",
            "",
            raw_sub,
            flags=re.IGNORECASE,
        ).strip()
        if len(cleaned_sub) in range(3, 80):
          ep_title = cleaned_sub

      # Jeśli PolishTeam ma "Tytuł serialu - Tytuł odcinka" bezpośrednio w <title>
      if not ep_title and re.search(r"\s+[\-–]\s+", raw_title):
        parts = re.split(r"\s+[\-–]\s+", raw_title, maxsplit=1)
        if len(parts) == 2 and len(parts[1].strip()) in range(2, 80):
          series_name = parts[0].strip()
          ep_title = parts[1].strip()

      if not ep_title:
        ep_title = extract_subtitle_from_desc(desc_text)

      # Formatowanie numeru:
      # - wielosezonowy (jest season): 0105, 1105
      # - jednosezonowy (brak season, np. Ep045): 05, 45, 145
      if season is not None:
        ep_formatted = f"{season:02d}{e_num:02d}"
      else:
        ep_formatted = f"{e_num:02d}"

      # Docelowy układ: "Tytuł serialu - 0105 - Tytuł odcinka" lub "Tytuł serialu - 45"
      if ep_title:
        title_el.text = f"{series_name} - {ep_formatted} - {ep_title}"
      else:
        title_el.text = f"{series_name} - {ep_formatted}"

      updated_count += 1

  print(f"Zaktualizowano metadane dla {updated_count} audycji.")
  xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
  with gzip.open(OUTPUT_FILE, "wb") as f_out:
    f_out.write(xml_bytes)
  print("Zapisano plik:", OUTPUT_FILE)


if __name__ == "__main__":
  main()
import gzip
import os
import re
import urllib.request
from lxml import etree as ET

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


def extract_season_and_episode(text):
  if not text:
    return None, None

  season = None
  episode = None

  # 1. Szukanie sezonu (S01, S1, Sezon 2, Seria 2)
  s_match = re.search(r"(?:Sezon|Seria|S)\s*0*(\d+)", text, re.IGNORECASE)
  if s_match:
    season = int(s_match.group(1))
  else:
    r_match = re.search(
        r"(?:Sezon|Seria)\s+(I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII|XIII|XIV|XV)\b",
        text,
        re.IGNORECASE,
    )
    if r_match:
      season = ROMAN_MAP.get(r_match.group(1).upper())

  # 2. Szukanie odcinka (Ep045, Ep4, Odc. 5, E05, Odcinek 12)
  e_match = re.search(
      r"(?:Odcinek|Odc\.?|Ep\.?|E)\s*0*(\d+)", text, re.IGNORECASE
  )
  if e_match:
    episode = int(e_match.group(1))

  return season, episode


def extract_subtitle_from_desc(desc_text):
  if not desc_text:
    return None
  sub_match = re.search(
      r"(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+(?:/\d+)?\s*[\)\]]?\s*[:\-–]\s*([^\.\n\(]+)",
      desc_text,
      re.IGNORECASE,
  )
  if sub_match:
    candidate = sub_match.group(1).strip()
    if len(candidate) in range(3, 80):
      return candidate
  return None


def is_technical_episode_label(text):
  # Sprawdza, czy podtytuł to wyłącznie techniczny numer typu "S11 Ep5", "Ep045", "Odc. 4"
  if not text:
    return True
  cleaned = re.sub(
      r"^(?:Sezon|Seria|S|Odcinek|Odc\.?|Ep\.?|E|\d+|[\s\.,\-–:/\(\)])+$",
      "",
      text.strip(),
      flags=re.IGNORECASE,
  )
  return len(cleaned) == 0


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
    sub_el = programme.find("sub-title")

    if title_el is None or not title_el.text:
      continue

    base_title = title_el.text.strip()
    desc_text = desc_el.text if desc_el is not None else ""
    raw_sub = sub_el.text.strip() if (sub_el is not None and sub_el.text) else ""

    # Szukaj sezonu i odcinka najpierw w podtytule (np. "S11 Ep5", "Ep045"), a potem w opisie
    s_sub, e_sub = extract_season_and_episode(raw_sub)
    s_desc, e_desc = extract_season_and_episode(desc_text)

    season = s_sub if s_sub is not None else s_desc
    episode = e_sub if e_sub is not None else e_desc

    # Ustal prawdziwy tytuł odcinka (pomiń techniczne napisy typu "S11 Ep5" lub "Ep045")
    real_subtitle = None
    if raw_sub and not is_technical_episode_label(raw_sub):
      # Wyczyść ewentualny doklejony prefiks odcinka z podtytułu, np. "S1 Ep4 - Tytuł" -> "Tytuł"
      cleaned_sub = re.sub(
          r"^(?:(?:Sezon|Seria|S)\s*\d+\s*[\s,\-–:/]*)?(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+\s*[\s,\-–:/]*",
          "",
          raw_sub,
          flags=re.IGNORECASE,
      ).strip()
      if len(cleaned_sub) in range(3, 80):
        real_subtitle = cleaned_sub

    if not real_subtitle:
      real_subtitle = extract_subtitle_from_desc(desc_text)

    # Usuń <sub-title> pod tytułem głównym (żeby nie dublować numerów pod spodem)
    if sub_el is not None:
      programme.remove(sub_el)

    if episode is not None:
      # Wyczyść stare tagi episode-num z źródła (żeby Sparkle nie doklejał S11 Ep5 obok tytułu)
      for old_ep in programme.findall("episode-num"):
        programme.remove(old_ep)

      s_num = max(1, season) if season else 1
      e_num = max(1, episode)

      # Zostaw czysty tag xmltv_ns wyłącznie dla mechanizmu nagrywania serii w DVR
      ep_ns = ET.SubElement(programme, "episode-num", {"system": "xmltv_ns"})
      ep_ns.text = f"{s_num - 1}.{e_num - 1}.0/1"

      # Formatowanie numeru:
      # - wielosezonowy (jest season): 0105, 1105
      # - jednosezonowy (brak season, np. Ep045): 05, 45, 145
      if season is not None:
        ep_formatted = f"{season:02d}{e_num:02d}"
      else:
        ep_formatted = f"{e_num:02d}"

      # Układ: "Tytuł serialu - 0105 - Tytuł odcinka" lub "Tytuł serialu - 45"
      if real_subtitle:
        title_el.text = f"{base_title} - {ep_formatted} - {real_subtitle}"
      else:
        title_el.text = f"{base_title} - {ep_formatted}"

      updated_count += 1

  print(f"Zaktualizowano metadane dla {updated_count} audycji.")
  xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
  with gzip.open(OUTPUT_FILE, "wb") as f_out:
    f_out.write(xml_bytes)
  print("Zapisano plik:", OUTPUT_FILE)


if __name__ == "__main__":
  main()
