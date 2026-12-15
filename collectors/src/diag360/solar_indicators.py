"""
i176 - Puissance solaire installée par habitant (W/hab).

Source: ODRÉ / Écolab
https://www.data.gouv.fr/datasets/puissance-solaire-installee
Géographie: COG 2025. Population municipale: epci_membres.csv.
Les communes absentes ne sont pas imputées à zéro. Les sommes partielles
représentent la puissance recensée; un territoire sans données reste NaN.
"""

import argparse
from logging import DEBUG, getLogger

import pandas as pd
from diag360.paths import PROCESSED_DIR, RAW_DIR, ensure_dirs
from diag360.utils.files import download_file, save_output
from diag360.utils.logger import configure_logging

logger = getLogger(__name__)

INDICATOR_ID = "i176"
INDICATORS = {INDICATOR_ID: "Puissance solaire installée par habitant"}

MGP_SIREN = "200054781"
SOLAR_URL = "https://data.gouv.fr/api/1/datasets/r/210519dc-432a-4365-b81b-bf87ac714732"
SOLAR_FILENAME = "puissance_solaire_commune.csv"

COG_URL = "https://www.insee.fr/fr/statistiques/fichier/8377162/v_commune_2025.csv"
COG_FILENAME = "v_commune_2025.csv"

DISTRICT_MAPPING = {
    **{str(code): "75056" for code in range(75101, 75121)},
    **{str(code): "13055" for code in range(13201, 13217)},
    **{str(code): "69123" for code in range(69381, 69390)},
}

# Historical correspondences absent from COG 2025
# Source: INSEE historical records
HISTORICAL_MAPPING = {
    "12279": "12223",  # La Terrisse
    "38293": "38560",  # Panissage
    "85166": "85194",  # Olonne-sur-Mer
}

# Municipalities without an EPCI and Saint-Martin
EXPECTED_EXCLUSIONS = {"22016", "29083", "29155", "85113", "97801"}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Analyse les arguments de la ligne de commande."""

    parser = argparse.ArgumentParser(
        description="Puissance solaire installée par habitant (W/hab)."
    )

    parser.add_argument(
        "--commune",
        action="store_true",
        help="Calculer l'indicateur à la maille communale.",
    )

    parser.add_argument(
        "indicator",
        nargs="?",
        choices=tuple(INDICATORS),
        help=argparse.SUPPRESS,
    )

    parser.add_argument(
        "-d",
        "--debug",
        action="store_true",
        help="Activer les messages de débogage.",
    )

    return parser.parse_args(argv)


def load_territorial_reference() -> pd.DataFrame:
    """Charge et valide le référentiel des communes et de leurs EPCI/EPT."""

    df_epci = pd.read_csv(
        RAW_DIR / "epci_membres.csv",
        sep=",",
        encoding="UTF-8",
        dtype={"siren": str, "dept_epci": str, "code_insee": str},
    )

    if df_epci[["code_insee", "siren"]].isna().any().any():
        raise ValueError("Missing territorial identifiers")

    if df_epci.duplicated(["code_insee", "siren"]).any():
        raise ValueError("Duplicated municipality-EPCI memberships")

    df_epci["pop_mun_commune"] = pd.to_numeric(
        df_epci["pop_mun_commune"], errors="raise"
    )

    if (
        df_epci["pop_mun_commune"].isna().any()
        or (df_epci["pop_mun_commune"] < 0).any()
    ):
        raise ValueError("Invalid municipal population")

    logger.debug(
        "Référentiel chargé : %d lignes, %d communes, %d territoires",
        len(df_epci),
        df_epci["code_insee"].nunique(),
        df_epci["siren"].nunique(),
    )

    return df_epci


def load_solar_data() -> pd.DataFrame:
    """Télécharge et charge les données communales de puissance solaire."""

    download_file(
        SOLAR_URL,
        extract_to=str(RAW_DIR),
        filename=SOLAR_FILENAME,
    )

    df_solar = pd.read_csv(
        RAW_DIR / SOLAR_FILENAME,
        sep=None,
        engine="python",
        dtype=str,
    )

    logger.debug("Données solaires chargées : %d lignes", len(df_solar))

    return df_solar


def prepare_solar_data(
    df_solar: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.Timestamp]:
    """Sélectionne le dernier millésime et agrège les puissances par commune."""

    df_solar = df_solar.copy()

    df_solar["date_mesure"] = pd.to_datetime(
        df_solar["date_mesure"], format="%Y-%m-%d", errors="raise"
    )

    df_solar["valeur"] = pd.to_numeric(df_solar["valeur"], errors="raise")

    # Use the latest available solar snapshot
    latest_date = df_solar["date_mesure"].max()

    df_latest = df_solar[df_solar["date_mesure"] == latest_date].copy()

    key_columns = [
        "date_mesure",
        "geocode_commune",
        "type_installation",
        "vecteur",
    ]

    if df_latest.empty or df_latest[key_columns + ["valeur"]].isna().any().any():
        raise ValueError("Empty or incomplete solar snapshot")

    if not df_latest["vecteur"].eq("Solaire").all():
        raise ValueError("Unexpected energy vector")

    if df_latest.duplicated(key_columns).any() or (df_latest["valeur"] < 0).any():
        raise ValueError("Duplicated or negative solar observations")

    # Aggregate installation type by municipality
    df_solar_comm = (
        df_latest.groupby("geocode_commune", as_index=False)
        .agg(puissance_solaire_mw=("valeur", "sum"))
        .rename(columns={"geocode_commune": "code_insee"})
    )

    logger.info("Date de mesure : %s", latest_date.date())

    logger.debug(
        "Données solaires : %d observations, %d communes avant harmonisation",
        len(df_latest),
        len(df_solar_comm),
    )

    return df_solar_comm, latest_date


def harmonize_districts(df_solar_comm: pd.DataFrame) -> pd.DataFrame:
    """Regroupe les arrondissements municipaux de Paris, Marseille et Lyon."""

    solar_codes = set(df_solar_comm["code_insee"])

    # Prevent double counting of parent municipalities and districts
    for parent_code in set(DISTRICT_MAPPING.values()):
        district_codes = {
            code for code, parent in DISTRICT_MAPPING.items() if parent == parent_code
        }

        if parent_code in solar_codes and district_codes & solar_codes:
            raise ValueError(f"Parent and districts both present: {parent_code}")

    df = df_solar_comm.copy()

    df["code_insee"] = df["code_insee"].replace(DISTRICT_MAPPING)

    df = df.groupby("code_insee", as_index=False).agg(
        puissance_solaire_mw=("puissance_solaire_mw", "sum")
    )

    logger.debug(
        "Harmonisation des arrondissements : %d -> %d codes géographiques",
        len(df_solar_comm),
        len(df),
    )

    return df


def load_cog() -> pd.DataFrame:
    """Télécharge et charge le Code officiel géographique 2025 de l'INSEE."""

    download_file(
        COG_URL,
        extract_to=str(RAW_DIR),
        filename=COG_FILENAME,
    )

    df_cog = pd.read_csv(
        RAW_DIR / COG_FILENAME,
        dtype=str,
        encoding="utf-8",
    )

    logger.debug("COG 2025 chargé : %d lignes", len(df_cog))

    return df_cog


def build_municipality_mapping(
    df_cog: pd.DataFrame,
    solar_codes: set[str],
    reference_communes: set[str],
) -> dict[str, str]:
    """Construit les correspondances entre anciens codes et communes actuelles."""

    cog_communes = set(df_cog.loc[df_cog["TYPECOM"] == "COM", "COM"])

    if reference_communes - cog_communes:
        raise ValueError("Territorial reference incompatible with COG 2025")

    remaining_codes = solar_codes - reference_communes

    df_cog_mapping = df_cog.loc[
        df_cog["TYPECOM"].isin(["COMD", "COMA"])
        & df_cog["COM"].isin(remaining_codes)
        & df_cog["COMPARENT"].isin(reference_communes),
        ["COM", "COMPARENT"],
    ].drop_duplicates()

    if df_cog_mapping["COM"].duplicated().any():
        raise ValueError("Ambiguous COG municipality mapping")

    cog_mapping = dict(zip(df_cog_mapping["COM"], df_cog_mapping["COMPARENT"]))

    municipality_mapping = {**cog_mapping, **HISTORICAL_MAPPING}

    invalid_targets = set(municipality_mapping.values()) - reference_communes

    if invalid_targets:
        raise ValueError(f"Mapping targets outside reference: {invalid_targets}")

    logger.debug(
        "Correspondances géographiques : %d issues du COG, %d historiques",
        len(cog_mapping),
        len(HISTORICAL_MAPPING),
    )

    return municipality_mapping


def harmonize_municipal_codes(
    df_solar_comm: pd.DataFrame,
    df_cog: pd.DataFrame,
    reference_communes: set[str],
) -> pd.DataFrame:
    """Harmonise les codes communaux et vérifie la conservation de la puissance."""

    power_before = df_solar_comm["puissance_solaire_mw"].sum()

    df = harmonize_districts(df_solar_comm)

    municipality_mapping = build_municipality_mapping(
        df_cog,
        set(df["code_insee"]),
        reference_communes,
    )

    # Retain the additive mapping scenario validated against ODRÉ EPCI data.
    # Seven EPCI had residual differences (up to 0.25 MW); exact additivity
    # was not independently established for each historical code.
    df["code_insee"] = df["code_insee"].replace(municipality_mapping)

    df = df.groupby("code_insee", as_index=False).agg(
        puissance_solaire_mw=("puissance_solaire_mw", "sum")
    )

    power_after = df["puissance_solaire_mw"].sum()

    if abs(power_before - power_after) >= 1e-6:
        raise ValueError("Solar power not conserved during geographical harmonization")

    logger.debug(
        "Puissance avant harmonisation : %.6f MW",
        power_before,
    )

    logger.debug(
        "Puissance après harmonisation : %.6f MW",
        power_after,
    )

    logger.debug(
        "Nombre de codes géographiques après harmonisation : %d",
        len(df),
    )

    return df


def check_geographical_coverage(
    df_solar_comm: pd.DataFrame,
    reference_communes: set[str],
) -> None:
    """Vérifie les exclusions géographiques par rapport au référentiel."""

    unmatched_solar = df_solar_comm.loc[
        ~df_solar_comm["code_insee"].isin(reference_communes)
    ]

    unmatched_codes = set(unmatched_solar["code_insee"])
    unexpected_codes = unmatched_codes - EXPECTED_EXCLUSIONS

    if unexpected_codes:
        raise ValueError(
            f"Unexpected unmatched solar codes: {sorted(unexpected_codes)}"
        )

    logger.debug(
        "Codes INSEE hors référentiel : %s",
        sorted(unmatched_codes),
    )

    logger.debug(
        "Puissance solaire exclue : %.6f MW",
        unmatched_solar["puissance_solaire_mw"].sum(),
    )


def prepare_municipal_data(df_merged: pd.DataFrame) -> pd.DataFrame:
    """Sélectionne une population et une puissance par commune."""

    # Retain the Métropole du Grand Paris population
    # for municipalities with multiple memberships.
    multiple_memberships = df_merged.duplicated("code_insee", keep=False)

    df = df_merged.loc[
        ~multiple_memberships | df_merged["siren"].eq(MGP_SIREN),
        ["code_insee", "puissance_solaire_mw", "pop_mun_commune"],
    ].copy()

    df = df.rename(columns={"pop_mun_commune": "population"})

    # Per-capita indicators are undefined for uninhabited municipalities
    df["population"] = df["population"].where(df["population"] > 0)

    logger.debug(
        "Communes à population nulle : %d",
        df["population"].isna().sum(),
    )

    return df.sort_values("code_insee")


def prepare_epci_data(df_merged: pd.DataFrame) -> pd.DataFrame:
    """Agrège la puissance solaire et la population par EPCI/EPT."""

    df = (
        df_merged.groupby("siren", as_index=False)
        .agg(
            puissance_solaire_mw=(
                "puissance_solaire_mw",
                lambda x: x.sum(min_count=1),
            ),
            population=("pop_mun_commune", "sum"),
        )
        .rename(columns={"siren": "id_epci"})
    )

    if (df["population"] <= 0).any():
        raise ValueError("Invalid territorial population")

    return df


def compute_indicator(
    df: pd.DataFrame,
    year: int,
) -> pd.DataFrame:
    """Calcule la puissance solaire installée par habitant en W/hab."""

    df = df.copy()

    df["valeur_brute"] = df["puissance_solaire_mw"] * 1e6 / df["population"]

    df["id_indicateur"] = INDICATOR_ID
    df["annee"] = year

    return df


def validate_output(
    df: pd.DataFrame,
    id_column: str,
    expected_ids: set[str],
) -> None:
    """Vérifie la couverture territoriale et la validité de l'indicateur."""

    if df[id_column].duplicated().any() or set(df[id_column]) != expected_ids:
        raise ValueError("Invalid output territorial coverage")

    if (df["valeur_brute"] < 0).any():
        raise ValueError("Negative indicator value")


def log_summary(df: pd.DataFrame) -> None:
    """Journalise les principaux résultats du calcul."""

    logger.info("Nombre de territoires : %d", len(df))

    logger.info(
        "Valeurs manquantes : %d",
        df["valeur_brute"].isna().sum(),
    )

    if logger.isEnabledFor(DEBUG):
        logger.debug(
            "Statistiques descriptives (W/hab) :\n%s",
            df["valeur_brute"].describe(),
        )


def main(argv: list[str] | None = None) -> None:
    """Calcule la puissance solaire installée par habitant."""

    args = parse_args(argv)
    configure_logging("DEBUG" if args.debug else "INFO")
    ensure_dirs()

    # Load territorial and solar data
    df_epci = load_territorial_reference()
    reference_communes = set(df_epci["code_insee"])

    df_solar = load_solar_data()
    df_solar_comm, latest_date = prepare_solar_data(df_solar)

    # Harmonize municipal geography
    df_cog = load_cog()

    df_solar_comm = harmonize_municipal_codes(
        df_solar_comm,
        df_cog,
        reference_communes,
    )

    check_geographical_coverage(df_solar_comm, reference_communes)

    # Merge solar power with the territorial reference
    df_merged = df_epci.merge(
        df_solar_comm, on="code_insee", how="left", validate="many_to_one"
    )

    # Prepare the selected geographical level
    if args.commune:
        logger.info("Maille géographique : commune")

        df = prepare_municipal_data(df_merged)
        id_column = "code_insee"
        expected_ids = reference_communes
        output_dir = PROCESSED_DIR / "communes"

    else:
        logger.info("Maille géographique : EPCI/EPT")

        df = prepare_epci_data(df_merged)
        id_column = "id_epci"
        expected_ids = set(df_epci["siren"])
        output_dir = PROCESSED_DIR

    # Compute and validate the indicator
    df = compute_indicator(df, latest_date.year)
    validate_output(df, id_column, expected_ids)
    log_summary(df)

    # Export standard Diag360 CSV
    output_columns = [id_column, "id_indicateur", "valeur_brute", "annee"]

    output_dir.mkdir(parents=True, exist_ok=True)
    save_output(df[output_columns], output_dir / INDICATOR_ID)


if __name__ == "__main__":
    main()
