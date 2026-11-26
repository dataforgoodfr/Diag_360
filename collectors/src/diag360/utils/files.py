"""Opérations fichiers génériques : téléchargement, extraction, etc."""

import os
import zipfile
from logging import getLogger
from pathlib import Path

import pandas as pd
import requests

logger = getLogger(__name__)

OUTPUT_FORMATS = ("csv", "xlsx", "both")


def download_file(url: str, extract_to: str = ".", filename: str | None = None) -> None:
    """
    Télécharge un fichier depuis une URL et l'enregistre localement.

    Le fichier est téléchargé uniquement s'il n'existe pas déjà
    dans le répertoire de destination.

    Parameters
    ----------
    url : str
        URL du fichier à télécharger.
    extract_to : str, optional
        Répertoire de destination du fichier (par défaut : répertoire courant).
    filename : str
        Nom du fichier local (avec extension).
    """

    if not os.path.exists(extract_to):
        os.makedirs(extract_to, exist_ok=True)
        logger.info("Dossier créé : %s", extract_to)

    filename = os.path.join(extract_to, filename)

    if not os.path.exists(filename):
        response = requests.get(url)
        response.raise_for_status()
        logger.info("Téléchargement du fichier: %s", filename)

        with open(filename, "wb") as f:
            f.write(response.content)
        logger.info("Fichier téléchargé avec succès: %s", filename)


def extract_zip(zip_filename: str, extract_to: str = ".") -> None:
    """
    Extrait le contenu d'une archive ZIP dans un répertoire cible.

    Parameters
    ----------
    zip_filename : str
        Chemin vers le fichier ZIP à extraire.
    extract_to : str, optional
        Répertoire de destination des fichiers extraits
        (par défaut : répertoire courant).

    Raises
    ------
    FileNotFoundError
        Si le fichier ZIP n'existe pas.
    zipfile.BadZipFile
        Si le fichier fourni n'est pas une archive ZIP valide.
    """

    with zipfile.ZipFile(zip_filename, "r") as z:
        z.extractall(extract_to)
    logger.info("Extraction terminée dans le dossier: %s", extract_to)


def save_output(df: pd.DataFrame, path: Path, index=False):
    f = path.with_suffix(".csv")
    df.to_csv(f, index=index)
    logger.info("Fichier sauvegardé: %s", f)
