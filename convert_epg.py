import gzip
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

# Wklej tutaj swój link .xml.gz z PolishTeam EPG (lub pltv.gz z epg.ovh)
EPG_URL = os.environ.get("EPG_URL", "TUTAJ_WKLEJ_SWOJ_LINK_XML_GZ")
OUTPUT_FILE = "epg_sparkle.xml.gz"
https://epg.pvh/pltv.gz

def parse_episode_info(desc_text):
  if not desc_text:
    return None, None, None

  season = None
  episode = None
  subtitle = None

  # Szukanie sezonu (np. Sezon 2, S02, S2, Seria 2)
  s_match = re.search(
      r"(?:Sezon|Seria|S)\s*0*(\d+)", desc_text, re.IGNORECASE
  )
  if s_match:
    season = int(s_match.group(1))

  # Szukanie odcinka (np. Odc. 5, Odcinek 5, E05, Ep. 5, odc. 5/12)
  e_match = re.search(
      r"(?:Odcinek|Odc\.?|Ep\.?|E)\s*0*(\d+)", desc_text, re.IGNORECASE
  )
  if e_match:
    episode = int(e_match.group(1))

  # Próba wyciągnięcia tytułu odcinka po dwukropku lub myślniku na początku opisu
  # np. "Odc. 5: Powrót do domu. Opis fabuły..."
  sub_match = re.search(
      r"(?:Odcinek|Odc\.?|Ep\.?|E)\s*\d+(?:/\d+)?\s*[:\-–]\s*([^\.\n]+)",
      desc_text,
      re.IGNORECASE,
  )
  if sub_match:
    candidate = sub_match.group(1).strip()
    if 2 < len(candidate) < 80:
      subtitle = candidate

  return season, episode, subtitle


def main():
  print("Pobieranie EPG...")
  req = urllib.request.Request(EPG_URL, headers={"User-Agent": "Mozilla/5.0"})
  with urllib.request.urlopen(req) as response:
    raw_data = response.read()

  if EPG_URL.endswith(".gz"):
    xml_data = gzip.decompress(raw_data)
  else:
    xml_data = raw_data

  print("Przetwarzanie XML...")
  root = ET.fromstring(xml_data)
  updated_count = 0

  for programme in root.findall("programme"):
    desc_el = programme.find("desc")
    desc_text = desc_el.text if desc_el is not None else ""

    season, episode, subtitle = parse_episode_info(desc_text)

    # Dodaj <sub-title>, jeśli nie istnieje, a znaleziono tytuł odcinka
    if subtitle and programme.find("sub-title") is None:
      sub_el = ET.SubElement(programme, "sub-title", {"lang": "pl"})
      sub_el.text = subtitle

    # Dodaj <episode-num system="xmltv_ns">, jeśli znaleziono numer odcinka
    if episode is not None:
      # Usuń istniejące niepełne tagi, jeśli trzeba, lub dodaj standard xmltv_ns
      has_xmltv_ns = any(
          el.attrib.get("system") == "xmltv_ns"
          for el in programme.findall("episode-num")
      )
      if not has_xmltv_ns:
        s_val = (season - 1) if (season and season > 0) else 0
        e_val = (episode - 1) if episode > 0 else 0
        ep_el = ET.SubElement(
            programme, "episode-num", {"system": "xmltv_ns"}
        )
        ep_el.text = f"{s_val}.{e_val}."
        updated_count += 1

  print(f"Zaktualizowano metadane dla {updated_count} audycji.")
  xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
  with gzip.open(OUTPUT_FILE, "wb") as f_out:
    f_out.write(xml_bytes)
  print("Zapisano plik:", OUTPUT_FILE)


if __name__ == "__main__":
  main()

