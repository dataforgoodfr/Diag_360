from logging import getLogger
from urllib.parse import quote

import pandas as pd

logger = getLogger(__name__)


def read_indics_src() -> pd.DataFrame:
    # Read indics sources
    document_id = "1SDqc8Yt1GqEZa56f8xkKUEKmei3-WlE76kSQIpnZXgA"
    tab_name = quote("Table Indicateurs-Sources_V3")
    full_url = f"https://docs.google.com/spreadsheets/d/{document_id}/gviz/tq?tqx=out:csv&sheet={tab_name}"

    df_sources = pd.read_csv(
        full_url
    )  # .dropna(axis="columns", how="all", inplace=True)
    df_sources = df_sources[
        [
            "ID_indicateurs",
            "Libellé_indicateurs",
            "Référent.e",
            "Domaine_Source_V1",
            "URL Source_V1",
        ]
    ].dropna(how="all")
    logger.debug("df_sources.shape: %s", df_sources.shape)
    logger.debug("Aperçu:\n%s", df_sources.head())
    return df_sources
