"""
i166 Part de la surface agricole irriguée dans la SAU en 2020

Les données proviennent de https://www.data.gouv.fr/datasets/part-de-la-superficie-irriguee-dans-la-superficie-agricole-utilisee-sau-en-2020

Le script récupère les données, les nettoient et groupe les valeurs par epci avant de calculer la moyenne
"""

import pandas as pd
from logging import getLogger
from diag360.utils.files import download_file, save_output
from diag360.paths import RAW_DIR, PROCESSED_DIR
from diag360.utils.logger import configure_logging

# from diag360.utils.project import setup_dirs
INDICATEUR = "i166"
INDICATORS = {INDICATEUR: "Nombre de moyens de risques "}
COMMON_NAME = "i166_irrigation_sau"
FILENAME_CSV = f"{COMMON_NAME}.csv"

configure_logging()
logger = getLogger(__name__)


def main(argv: list[str] | None = None) -> pd.DataFrame:
    """
    Télécharge les données de la part de surface irriguée depuis data.gouv.fr
    Les données sont enregistrées par commune, on fait donc un regroupement par EPCI
    """

    dl = download_file(
        "https://www.data.gouv.fr/api/1/datasets/r/813fd023-0234-4856-8ecf-b5199a4e5f7f",
        RAW_DIR,
        FILENAME_CSV,
    )

    df = pd.read_csv(RAW_DIR / FILENAME_CSV, delimiter=";")

    # Les valeurs nulles dans la colonne part_irr_SAU_2020 signifie que la donnée n'est pas disponible
    # On retire les lignes avec une valeur nulle pour ne pas les prendre en compte
    df.dropna(subset="part_irr_SAU_2020")

    results = df[["epci", "part_irr_SAU_2020"]].groupby("epci").mean().reset_index()

    results = results.rename(
        columns={"epci": "id_epci", "part_irr_SAU_2020": "valeur_brute"}
    )

    results.valeur_brute = results.valeur_brute.round(2)

    results["annee"] = 2020
    results["id_indicateur"] = "i166"

    file_results = f"{INDICATEUR}.csv"

    save_output(results, PROCESSED_DIR / file_results)

    return results


if __name__ == "__main__":
    results = main()
