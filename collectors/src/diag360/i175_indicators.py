"""
i175 Nombre de jours de dépassement du seuil d'O3

Les données proviennent de https://www.data.gouv.fr/datasets/pollution-a-lozone-nombre-de-jours-de-depassement-du-seuil-reglementaire-de-lozone-moyenne-3-ans-en-2024

Le script récupère les données au format geojson au niveau communale, utilise le fichier intercomunalites.geojson pour le découpage par epci et calcule la moyenne
"""

import geopandas as gpd

from diag360.utils.files import download_file, save_output
from diag360.paths import RAW_DIR, PROCESSED_DIR

from logging import getLogger
from diag360.utils.logger import configure_logging
from diag360.utils.epcis import get_epcis_geojson


INDICATEUR = "i175"
INDICATORS = {INDICATEUR: "Nombre de jours de dépassement O3 "}
FILENAME_GEOJSON = f"{INDICATEUR}.geojson"

configure_logging()
logger = getLogger(__name__)


def main(argv: list[str] | None = None) -> pd.DataFrame:
    """
    Télécharge les données de seuil d'O3 sous format geojson depuis data.gouv.fr
    Un redécoupage est fait avec les informations des ECPI également en geojson
    """

    dl = download_file(
        "https://www.data.gouv.fr/api/1/datasets/r/a3701d46-319b-481c-9120-e0e530299bc5",
        RAW_DIR,
        FILENAME_GEOJSON,
    )

    df = gpd.read_file(RAW_DIR / FILENAME_GEOJSON)

    df_epci = get_epcis_geojson()

    # Correspondance des mailles avec les infos ECPI
    inter = gpd.overlay(df_epci, df, how="intersection", keep_geom_type=True)

    # Chaque zone ECPI contient plusieurs mailles, on prends la moyenne des valeurs
    results = inter[["epci", "valeur"]].groupby("epci").mean()

    results = results.reset_index()
    results = results.rename(columns={"epci": "id_epci", "valeur": "valeur_brute"})

    results["annee"] = 2024
    results["id_indicateur"] = "i175"

    # Arrondi au plus proche et conversion en int car il s'agit d'un nombre de jours
    results.valeur_brute = results.valeur_brute.round().apply(int)

    file_results = f"{INDICATEUR}.csv"

    save_output(results, PROCESSED_DIR / file_results)

    return results


if __name__ == "__main__":
    results = main()
