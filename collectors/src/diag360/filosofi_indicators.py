"""
Indicateurs de revenus et d'inégalités de niveau de vie, par EPCI.

i170  Indice de Gini (sans unité)

https://www.insee.fr/fr/statistiques/7756855

Source : INSEE – Fichier localisé social et fiscal (Filosofi) 2021
Base   : Structure et distribution des revenus, inégalité des niveaux
         de vie en 2021
Fichier : indic-struct-distrib-revenu-2021-SUPRA_csv.zip

Lecture directe de la variable GI21 (indice de Gini des niveaux de vie)
dans les fichiers de distribution des revenus disponibles.

L'indice de Gini mesure les inégalités de répartition des niveaux de vie.
Il est compris entre 0 (égalité parfaite) et 1 (inégalité maximale).
La valeur publiée par l'INSEE est conservée sans transformation.

Les données sont extraites à trois niveaux géographiques :
- EPCI : FILO2021_DISP_EPCI.csv
- EPT  : FILO2021_DISP_EPT.csv
- DEP  : FILO2021_DISP_DEP.csv (Paris uniquement)

Pour Paris, les périmètres communal et départemental étant identiques,
la valeur départementale (75) est associée au code commune (75056),
conformément au référentiel territorial du projet.

Les données Filosofi 2021 correspondent à la géographie administrative
au 1er janvier 2022 et couvrent la France métropolitaine, la Martinique
et La Réunion.

Les collectivités du référentiel absentes de la source sont conservées
dans le fichier de sortie avec une valeur manquante (NaN), sans imputation
ni extrapolation.

Usage:
uv run diag360-filosofi              # tous les indicateurs
uv run diag360-filosofi i170         # sélection de l'indicateur
uv run diag360-filosofi --debug      # mode debug

maj script : 15/12/2026
"""

import argparse
from io import BytesIO
from logging import getLogger
from zipfile import ZipFile

import pandas as pd
import requests
from diag360.paths import PROCESSED_DIR, ensure_dirs
from diag360.utils.epcis import get_list_siren
from diag360.utils.files import save_output
from diag360.utils.logger import configure_logging

logger = getLogger(__name__)

INDICATORS = {"i170": "Indice de Gini"}

YEAR = 2021

URL = (
    "https://www.insee.fr/fr/statistiques/fichier/7756855/"
    "indic-struct-distrib-revenu-2021-SUPRA_csv.zip"
)


def read_gini(archive: ZipFile, level: str) -> pd.DataFrame:
    """Lit les indices de Gini à une maille géographique donnée."""
    filename = f"FILO{YEAR}_DISP_{level}.csv"

    with archive.open(filename) as file:
        return pd.read_csv(
            file,
            sep=";",
            decimal=",",
            usecols=["CODGEO", "GI21"],
            dtype={"CODGEO": str, "GI21": float},
        )


def load_gini() -> pd.DataFrame:
    """Télécharge et extrait les indices de Gini de Filosofi."""
    logger.info("Téléchargement de Filosofi %d", YEAR)

    response = requests.get(URL, timeout=60)
    response.raise_for_status()

    with ZipFile(BytesIO(response.content)) as archive:
        epci = read_gini(archive, "EPCI")
        ept = read_gini(archive, "EPT")
        dep = read_gini(archive, "DEP")

    # Paris est identifié par son code commune dans Diag360.
    # Les périmètres communal et départemental sont identiques.
    paris = dep.loc[dep["CODGEO"] == "75"].copy()
    paris["CODGEO"] = "75056"

    logger.info("EPCI : %d", len(epci))
    logger.info("EPT : %d", len(ept))
    logger.info("Paris : %d", len(paris))

    df = pd.concat([epci, ept, paris], ignore_index=True)

    return df.rename(columns={"CODGEO": "id_epci", "GI21": "valeur_brute"})


def compute_gini(df: pd.DataFrame) -> pd.DataFrame:
    """Aligne les indices de Gini sur le référentiel Diag360."""
    epci = pd.DataFrame({"id_epci": get_list_siren()}).drop_duplicates()

    result = epci.merge(
        df,
        on="id_epci",
        how="left",
        validate="one_to_one",
    )

    result["id_indicateur"] = "i170"
    result["annee"] = YEAR

    return result[["id_epci", "id_indicateur", "valeur_brute", "annee"]]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("indicators", nargs="*")
    parser.add_argument("-d", "--debug", action="store_true")
    args = parser.parse_args(argv)

    if set(args.indicators) - INDICATORS.keys():
        parser.error("Indicateur invalide.")

    configure_logging("DEBUG" if args.debug else "INFO")
    ensure_dirs()

    df = load_gini()
    logger.info("Collectivités dans Filosofi : %d", len(df))

    result = compute_gini(df)

    logger.info("EPCI du référentiel : %d", len(result))
    logger.info("Valeurs manquantes : %d", result["valeur_brute"].isna().sum())
    logger.debug("Statistiques :\n%s", result["valeur_brute"].describe())

    save_output(result, PROCESSED_DIR / "i170")


if __name__ == "__main__":
    main()
