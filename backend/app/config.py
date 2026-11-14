"""Configuration centrale : chemins et réglages, surchargeables par variables d'environnement."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # starwars-kb/
DATA_DIR = Path(os.getenv("SWKB_DATA_DIR", ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
DUMP_7Z = RAW_DIR / "dump" / "starwars_pages_current.xml.7z"
DUMP_XML = RAW_DIR / "dump" / "starwars_pages_current.xml"
DB_PATH = Path(os.getenv("SWKB_DB", DATA_DIR / "processed" / "kb.sqlite"))

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("SWKB_LLM_MODEL", "gemma4:12b")
EMBED_MODEL = os.getenv("SWKB_EMBED_MODEL", "nomic-embed-text")

WIKI_BASE_URL = "https://starwars.fandom.com/wiki/"
