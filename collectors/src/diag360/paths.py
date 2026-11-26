"""Emplacements des données du projet diag360.

La racine est résolue une seule fois, ici :
  1. variable d'environnement DIAG360_ROOT si définie ;
  2. sinon racine du projet déduite de ce fichier
     (src/diag360/paths.py → 2 niveaux au-dessus).
"""

import os
from pathlib import Path

BASE_DIR = Path(os.environ.get("DIAG360_ROOT", Path(__file__).resolve().parents[2]))

RAW_DIR = BASE_DIR / "data" / "raw"
PROCESSED_DIR = BASE_DIR / "data" / "processed"


def ensure_dirs() -> None:
    """Crée les répertoires de données s'ils manquent."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
