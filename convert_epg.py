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


def clean_series_title(title):
  # Usuwa z tytułu serialu doklejone przez źródło numery typu ", odc. 5", "(S01E05)", "S1 Ep4", "Ep045"
  cleaned = re.sub(
      r"[\s,\(\[\-–:]+(?:(?:Sezon|Seria|S)\s*\d+[\s,\-–:/]*)?(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+(?:/\d+)?[\)\]]?\s*$",
      "",
      title,
      flags=re.IGNORECASE,
  )
  return cleaned.strip()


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

    # Szukaj sezonu i odcinka w tytule, podtytule i opisie
    s_tit, e_tit = extract_season_and_episode(raw_title)
    s_sub, e_sub = extract_season_and_episode(raw_sub)
    s_desc, e_desc = extract_season_and_episode(desc_text)

    season = (
        s_tit
        if s_tit is not None
        else (s_sub if s_sub is not None else s_desc)
    )
    episode = (
        e_tit
        if e_tit is not None
        else (e_sub if e_sub is not None else e_desc)
    )

    # Usuń wszystkie stare podtytuły i tagi episode-num
    for old_sub in programme.findall("sub-title"):
      programme.remove(old_sub)
    for old_ep in programme.findall("episode-num"):
      programme.remove(old_ep)

    if episode is not None:
      e_num = max(1, episode)

      series_name = raw_title
      ep_title = None

      # 1. Sprawdź podtytuł
      if raw_sub and not is_technical_episode_label(raw_sub):
        cleaned_sub = re.sub(
            r"^(?:(?:Sezon|Seria|S)\s*\d+\s*[\s,\-–:/]*)?(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+\s*[\s,\-–:/]*",
            "",
            raw_sub,
            flags=re.IGNORECASE,
        ).strip()
        if len(cleaned_sub) in range(3, 80):
          ep_title = cleaned_sub

      # 2. Rozdziel "Tytuł serialu - Tytuł odcinka" lub "Tytuł serialu: Tytuł odcinka" z <title>
      if not ep_title:
        split_match = re.match(
            r"^(.+?)\s*(?:[\-–]|:)\s+(.+)$", raw_title
        )
        if split_match and len(split_match.group(2).strip()) in range(2, 80):
          series_name = split_match.group(1).strip()
          ep_title = split_match.group(2).strip()

      # 3. Wyczyść nazwę serialu ze starych oznaczeń odcinka (np. ", odc. 5" lub "S1 Ep4")
      series_name = clean_series_title(series_name)
      if ep_title:
        ep_title = clean_series_title(ep_title)

      if not ep_title:
        ep_title = extract_subtitle_from_desc(desc_text)

      # Wyczyść techniczny prefiks z opisu <desc>
      if desc_el is not None and desc_el.text:
        cleaned_desc = re.sub(
            r"^\s*\(?(?:(?:Sezon|Seria|S)\s*\d+[\s,\-–:/]*)?(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+(?:/\d+)?\)?[\s\.,\-–:]*",
            "",
            desc_el.text,
            flags=re.IGNORECASE,
        ).strip()
        if cleaned_desc:
          desc_el.text = cleaned_desc

      # Formatowanie numeru: 0105 (wielosezonowy) lub 05 / 45 (jednosezonowy)
      if season is not None:
        ep_formatted = f"{season:02d}{e_num:02d}"
      else:
        ep_formatted = f"{e_num:02d}"

      # Docelowy układ: "Tytuł serialu - 0105 - Tytuł odcinka"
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
