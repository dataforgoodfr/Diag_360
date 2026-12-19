import os
from logging import getLogger

import pandas as pd
from diag360.paths import RAW_DIR

logger = getLogger(__name__)


EPCI_FILE = "epci_membres.csv"


def get_epcis_names():
    file_path = os.path.join(RAW_DIR, EPCI_FILE)
    df_epci = pd.read_csv(
        str(file_path),
        sep=",",
        encoding="UTF-8",
        dtype={"siren": str, "dept_epci": str, "code_insee": str},
    )
    logger.info("Fichier lu: %s avec %d lignes.", file_path, len(df_epci))
    df_epci = (
        df_epci[["dept_epci", "siren", "epci_nom", "code_insee", "nom"]]
        .drop_duplicates()
        .rename(columns={"dept_epci": "dept"})
    )
    df_epci = df_epci.sort_values(by=["dept", "siren"])
    logger.info("Liste de référence : %d EPCIs", len(df_epci))
    return df_epci


def get_list_siren():
    df_epci = get_epcis_names()
    epcis = df_epci["siren"].to_list()
    return epcis
