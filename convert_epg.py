import gzip
import lzma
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


def smart_decompress(raw_data):
  if raw_data[:2] == b"\x1f\x8b":
    print("Wykryto kompresję GZIP")
    return gzip.decompress(raw_data)
  elif raw_data[:6] == b"\xfd7zXZ\x00":
    print("Wykryto kompresję XZ/LZMA")
    return lzma.decompress(raw_data)
  else:
    print("Plik nieskompresowany lub inny format")
    return raw_data


def sanitize_xml(xml_bytes):
  text = xml_bytes.decode("utf-8", errors="ignore")
  text = re.sub(r"<\?xml[^>]+\?>", "", text, count=1)
  text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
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
    if 2  0) else 1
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
