"""
Indicateurs BPE (Base permanente des équipements) agrégés par EPCI.

i171	Nombre d’épiceries et supérettes par commune
i174	Nombre de commissariats de police et d’unités de gendarmerie par commune

Source : Statistiques locales INSEE — API Melodi, dataset DS_BPE
Carte  : https://statistiques-locales.insee.fr/

Chaque entrée de INDICATORS décrit un indicateur : identifiant,
types d'équipements agrégés, périmètres géographiques interrogés.
Le même pipeline s'applique à tous : requêtes API -> somme des types
par EPCI et par année -> contrôle des EPCIs manquants -> export CSV
dans data/processed.

Usage:
uv run diag360-bpe                      # tous les indicateurs
uv run diag360-bpe i171 i174            # une sélection
uv run python -m diag360.bpe_indicators i171   # équivalent sans entry point

maj script : 19/11/2026
"""

import argparse
import json
import re
import urllib.request
from dataclasses import dataclass
from logging import getLogger

from diag360.utils.epcis import get_list_siren
import pandas as pd
from diag360.paths import PROCESSED_DIR, ensure_dirs
from diag360.utils.checks import check_missing_epci
from diag360.utils.files import save_output
from diag360.utils.logger import configure_logging

logger = getLogger(__name__)


@dataclass(frozen=True)
class BpeIndicator:
    ident: str  # ex. "i171"
    facility_types: list[str]  # codes FACILITY_TYPE à agréger
    dom: str  # FACILITY_DOM
    sdom: str  # FACILITY_SDOM
    comment: str  # libellé / notes sur les codes

    def urls(self) -> list[str]:
        """Construit les URLs API : un appel EPCI + un appel commune Paris."""
        params = "&".join(f"FACILITY_TYPE={t}" for t in self.facility_types)
        base = (
            f"https://api.insee.fr/melodi/data/DS_BPE"
            f"?FACILITY_DOM={self.dom}&FACILITY_SDOM={self.sdom}&{params}"
        )
        return [
            f"{base}&GEO=EPCI",
            f"{base}&GEO=2026-COM-75056",  # Paris
        ]


INDICATORS: dict[str, BpeIndicator] = {
    ind.ident: ind
    for ind in [
        BpeIndicator(
            ident="i171",
            facility_types=["B201", "B202"],  # Supérette, Épicerie
            dom="B",
            sdom="B2",
            comment="Nombre d'épiceries et supérettes par EPCI",
        ),
        BpeIndicator(
            ident="i174",
            facility_types=["A101", "A104", "A140"],  # Police, Gendarmerie
            dom="A",
            sdom="A1",
            comment="Nombre de commissariats de police et d'unités de gendarmerie",
        ),
    ]
}


def fetch_bpe_observations(urls: list[str]) -> pd.DataFrame:
    """
    Interroge l'API Melodi (DS_BPE) et retourne les observations en DataFrame.

    Parameters
    ----------
    urls : list[str]
        URLs de l'API INSEE (une par périmètre géographique, ex. EPCI + Paris).

    Returns
    -------
    pandas.DataFrame
        Colonnes : id_epci, annee, facility_type, valeur_brute.
    """
    records = []
    for url in urls:
        with urllib.request.urlopen(url) as response:
            json_data = json.loads(response.read())

        for obs in json_data["observations"]:
            # "2026-EPCI-200048015" ou "2026-COM-75056" -> code siren
            geo = re.sub(r"[0-9]+-(EPCI|COM)-", "", obs["dimensions"]["GEO"])
            records.append(
                {
                    "id_epci": str(geo),
                    "annee": obs["dimensions"]["TIME_PERIOD"],
                    "facility_type": obs["dimensions"]["FACILITY_TYPE"],
                    "valeur_brute": obs["measures"]["OBS_VALUE_NIVEAU"]["value"],
                }
            )
    return pd.DataFrame(records)


def run_bpe_indicator(
    indic: str,
    urls: list[str],
    agg: str = "sum",
) -> pd.DataFrame:
    """
    Pipeline complet pour un indicateur BPE agrégé par EPCI.

    Parameters
    ----------
    indic : str
        Identifiant de l'indicateur (ex. "i171").
    urls : list[str]
        URLs de l'API INSEE DS_BPE.
    agg : str
        Fonction d'agrégation pandas ("sum", "mean", ...).

    Returns
    -------
    pandas.DataFrame
        id_epci, id_indicateur, valeur_brute, annee.
    """
    ensure_dirs()

    data = fetch_bpe_observations(urls)
    logger.debug("data.shape: %s", data.shape)
    logger.debug("Aperçu:\n%s", data.head())

    # Somme des types d'équipements par EPCI et par année
    df = data.groupby(["id_epci", "annee"], as_index=False)["valeur_brute"].agg(agg)
    df["id_indicateur"] = indic
    df = df[["id_epci", "id_indicateur", "valeur_brute", "annee"]].sort_values(
        by="id_epci"
    )
    logger.debug("df.shape: %s", df.shape)
    logger.debug("Aperçu:\n%s", df.head())

    check_missing_epci(df)

    df = df[["id_epci", "id_indicateur", "valeur_brute", "annee"]].sort_values(
        by="id_epci"
    )
    logger.debug("df.shape: %s", df.shape)
    logger.debug("Aperçu:\n%s", df.head())

    save_output(df, PROCESSED_DIR / indic)
    return df


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Indicateurs BPE INSEE par EPCI")
    parser.add_argument("indicators", nargs="*", help="ex. i171 i174 (défaut : tous)")
    parser.add_argument(
        "--debug",
        "-d",
        action="store_true",
        default=False,
        help="Enable the debug mode",
    )
    args = parser.parse_args(argv)

    ensure_dirs()

    configure_logging("DEBUG" if args.debug else "INFO")

    indicators = args.indicators or list(INDICATORS)

    unknown = [i for i in indicators if i not in INDICATORS]
    if unknown:
        parser.error(f"Indicateurs inconnus : {sorted(unknown)}")

    for ident in indicators:
        ind = INDICATORS[ident]
        logger.info(f"\n=== {ident} : {ind.comment} ===")
        run_bpe_indicator(ident, ind.urls())


if __name__ == "__main__":
    main()
