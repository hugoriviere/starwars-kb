"""Configuration centrale : chemins et réglages, surchargeables par variables d'environnement."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # starwars-kb/


def _load_dotenv(path: Path) -> None:
    """Lit un .env minimal (CLE=valeur) sans dépendance ; les variables déjà définies gagnent."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_dotenv(ROOT / ".env")
DATA_DIR = Path(os.getenv("SWKB_DATA_DIR", ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
DUMP_7Z = RAW_DIR / "dump" / "starwars_pages_current.xml.7z"
DUMP_XML = RAW_DIR / "dump" / "starwars_pages_current.xml"
DB_PATH = Path(os.getenv("SWKB_DB", DATA_DIR / "processed" / "kb.sqlite"))
NOTEBOOK_DB = Path(os.getenv("SWKB_NOTEBOOK_DB", DATA_DIR / "notebook.sqlite"))  # seul fichier modifiable par l'agent
TRACES_DIR = Path(os.getenv("SWKB_TRACES_DIR", ROOT / "traces"))

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("SWKB_LLM_MODEL", "gemma4:12b")
EMBED_MODEL = os.getenv("SWKB_EMBED_MODEL", "nomic-embed-text")
NUM_CTX = int(os.getenv("SWKB_NUM_CTX", "8192"))
TEMPERATURE = float(os.getenv("SWKB_TEMPERATURE", "0.6"))  # > 0 : pass^3 mesure vraiment la régularité
KEEP_ALIVE = os.getenv("SWKB_KEEP_ALIVE", "5m")
# Threads CPU pour Ollama : par défaut Ollama n'en prend qu'une partie (mesuré : 18 -> 35 tok/s de lecture de prompt avec 12)
NUM_THREAD = int(os.getenv("SWKB_NUM_THREAD", str(os.cpu_count() or 8)))

WIKI_BASE_URL = "https://starwars.fandom.com/wiki/"
