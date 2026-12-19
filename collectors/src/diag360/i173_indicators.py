"""
i173 Nombre moyen de risques par commune recensé par GASPAR

Les données proviennent de https://www.data.gouv.fr/datasets/base-nationale-de-gestion-assistee-des-procedures-administratives-relatives-aux-risques-gaspar

Le script télécharge une archive zip contenant plusieurs fichiers csv, après extraction on utilise le fichier ddrm qui contient les différents risques pour chaque commune
"""

from logging import getLogger

import pandas as pd

from diag360.paths import PROCESSED_DIR, RAW_DIR
from diag360.utils.epcis import (
    get_epcis_names,
)
from diag360.utils.files import download_file, extract_zip, save_output
from diag360.utils.logger import configure_logging

INDICATEUR = "i173"
INDICATORS = {INDICATEUR: "Nombre de moyens de risques "}
FILENAME_ZIP = f"{INDICATEUR}.zip"

configure_logging()
logger = getLogger(__name__)


def create_cat_dict(df: pd.DataFrame) -> dict:
    """
    Crée un dictionnaire dee catégorie avec les catégorie majeures en clé
    et les sous-catégories en valeurs
    """
    cat_dict = {}

    # Liste des identifiants des catégories de risque
    ids_risq = [risq for risq in df["num_risque"].unique() if risq.isdigit()]
    for ind_risq in ids_risq:
        sub_list = cat_dict.setdefault(ind_risq[:2], [])
        if len(ind_risq) > 2:
            sub_list.append(ind_risq)

    return cat_dict


def cat_filter(cat_list, cat_dict):
    """
    Parcours une liste de catégorie, enlève les catégories majeures (représentées par un nombre à 2 chiffres dans le fichier)
    dont au moins une sous-catégorie se trouve dans la liste. Le reste des catégories est conservé
    """
    new_cat_list = []
    for cat in cat_list:
        if sub_cats := cat_dict.get(str(cat)):
            for sub in sub_cats:
                if sub in cat_list:
                    break
            else:
                new_cat_list.append(cat)
        else:
            new_cat_list.append(cat)

    return new_cat_list


def main(argv: list[str] | None = None) -> pd.DataFrame:
    """
    Télécharge les données GASPAR et utilise le fichier ddrm pour obtenir le nombre moyens de risques
    """

    download_file(
        "https://www.data.gouv.fr/api/1/datasets/r/d6fb9e18-b66b-499c-8284-46a3595579cc",
        RAW_DIR,
        FILENAME_ZIP,
    )

    extract_zip(RAW_DIR / FILENAME_ZIP, RAW_DIR)

    # On utilise le fichier ddrm qui contient les risques pour chaque commune
    df = pd.read_csv(
        next(iter(RAW_DIR.glob("ddrm_*"))),
        delimiter=";",
        dtype={"cod_commune": str, "siren": int},
    )

    cat_dict = create_cat_dict(df)

    # Groupe par commune avec la liste des catégories, filtre les catégories puis compte le nombre de catégorie par commune
    risq_commune = (
        df.groupby("cod_commune")
        .apply(lambda x: sorted([i for i in x.num_risque]))
        .apply(cat_filter, cat_dict=cat_dict)
        .apply(len)
        .reset_index(name="risq_count")
    )

    df_epci = get_epcis_names()

    # Fusion des dataframe sur le code commune et calcule du nombre moyen de risque
    results = (
        pd.merge(
            risq_commune,
            df_epci[["code_insee", "siren"]],
            left_on="cod_commune",
            right_on="code_insee",
        )[["siren", "risq_count"]]
        .groupby("siren")
        .mean()
    )

    results = results.reset_index()
    results = results.rename(columns={"siren": "id_epci", "risq_count": "valeur_brute"})

    results["annee"] = 2026
    results["id_indicateur"] = INDICATEUR
    # Arrondi au plus proche et conversion en int car il s'agit d'un nombre de risques
    results.valeur_brute = results.valeur_brute.round().apply(int)

    file_results = f"{INDICATEUR}.csv"
    # results.to_csv(PROCESSED_DIR / file_results, index=False)
    save_output(results, PROCESSED_DIR / file_results)

    return results


if __name__ == "__main__":
    results = main()
