from logging import getLogger

import pandas as pd
from diag360.utils.epcis import get_list_siren

logger = getLogger(__name__)


def check_missing_epci(df: pd.DataFrame) -> list[str]:
    """Affiche les écarts entre les EPCIs attendus et ceux obtenus."""
    expected = set(get_list_siren())
    obtained = set(df.id_epci)
    diff_obtained = obtained.difference(expected)
    diff_expected = expected.difference(obtained)
    if diff_obtained:
        logger.warning(
            "EPCIs inattendus : %d, %s", len(diff_obtained), sorted(diff_obtained)
        )
    else:
        logger.debug("Aucun EPCI inattendu.")
    if diff_expected:
        logger.warning(
            "EPCIs manquants : %d, %s", len(diff_expected), sorted(diff_expected)
        )
    else:
        logger.debug("Aucun EPCI manquant.")
    return list(diff_expected)
