"""
i176 - Puissance solaire installée par habitant (W/hab).

Source: ODRÉ / Écolab
https://www.data.gouv.fr/datasets/puissance-solaire-installee
Géographie: COG 2025. Population municipale: epci_membres.csv.
Les communes absentes ne sont pas imputées à zéro. Les sommes partielles
représentent la puissance recensée; un territoire sans données reste NaN.
"""

import argparse

import pandas as pd
from diag360.paths import PROCESSED_DIR, RAW_DIR, ensure_dirs
from diag360.utils.files import download_file, save_output

INDICATORS = {"i176": "Puissance solaire installée par habitant"}


def main(argv: list[str] | None = None) -> None:
    """Calcule la puissance solaire installée par habitant."""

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
        help=argparse.SUPPRESS,
    )

    args = parser.parse_args(argv)

    ensure_dirs()

    raw_dir = RAW_DIR
    indic = "i176"

    # Preserve geographic identifiers when loading the shared reference.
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

    reference_communes = set(df_epci["code_insee"])

    # Download and load municipal solar data
    solar_url = (
        "https://data.gouv.fr/api/1/datasets/r/210519dc-432a-4365-b81b-bf87ac714732"
    )

    solar_filename = "puissance_solaire_commune.csv"

    download_file(solar_url, extract_to=str(raw_dir), filename=solar_filename)

    df_solar = pd.read_csv(
        raw_dir / solar_filename, sep=None, engine="python", dtype=str
    )

    df_solar["date_mesure"] = pd.to_datetime(
        df_solar["date_mesure"], format="%Y-%m-%d", errors="raise"
    )

    df_solar["valeur"] = pd.to_numeric(df_solar["valeur"], errors="raise")

    # Use the latest available solar snapshot, including all installation types
    latest_date = df_solar["date_mesure"].max()

    df_latest = df_solar[df_solar["date_mesure"] == latest_date].copy()

    key_columns = ["date_mesure", "geocode_commune", "type_installation", "vecteur"]

    if df_latest.empty or df_latest[key_columns + ["valeur"]].isna().any().any():
        raise ValueError("Empty or incomplete solar snapshot")

    if not df_latest["vecteur"].eq("Solaire").all():
        raise ValueError("Unexpected energy vector")

    if df_latest.duplicated(key_columns).any() or (df_latest["valeur"] < 0).any():
        raise ValueError("Duplicated or negative solar observations")

    # Aggregate installation types by municipality
    df_solar_comm = (
        df_latest.groupby("geocode_commune", as_index=False)
        .agg(puissance_solaire_mw=("valeur", "sum"))
        .rename(columns={"geocode_commune": "code_insee"})
    )

    power_before = df_solar_comm["puissance_solaire_mw"].sum()

    # Harmonize municipal districts (Paris, Marseille, Lyon)
    arrondissement_mapping = {
        **{str(code): "75056" for code in range(75101, 75121)},
        **{str(code): "13055" for code in range(13201, 13217)},
        **{str(code): "69123" for code in range(69381, 69390)},
    }

    solar_codes = set(df_solar_comm["code_insee"])

    for parent_code in set(arrondissement_mapping.values()):
        district_codes = {
            code
            for code, parent in arrondissement_mapping.items()
            if parent == parent_code
        }

        if parent_code in solar_codes and district_codes & solar_codes:
            raise ValueError(f"Parent and districts both present: {parent_code}")

    df_solar_comm["code_insee"] = df_solar_comm["code_insee"].replace(
        arrondissement_mapping
    )

    df_solar_comm = df_solar_comm.groupby("code_insee", as_index=False).agg(
        puissance_solaire_mw=("puissance_solaire_mw", "sum")
    )

    # Load COG 2025 and harmonize historical municipal codes
    cog_url = "https://www.insee.fr/fr/statistiques/fichier/8377162/v_commune_2025.csv"

    cog_filename = "v_commune_2025.csv"

    download_file(cog_url, extract_to=str(raw_dir), filename=cog_filename)

    df_cog = pd.read_csv(raw_dir / cog_filename, dtype=str, encoding="utf-8")

    cog_communes = set(df_cog.loc[df_cog["TYPECOM"] == "COM", "COM"])

    if reference_communes - cog_communes:
        raise ValueError("Territorial reference incompatible with COG 2025")

    remaining_codes = set(df_solar_comm["code_insee"]) - reference_communes

    df_cog_mapping = df_cog.loc[
        df_cog["TYPECOM"].isin(["COMD", "COMA"])
        & df_cog["COM"].isin(remaining_codes)
        & df_cog["COMPARENT"].isin(reference_communes),
        ["COM", "COMPARENT"],
    ].drop_duplicates()

    if df_cog_mapping["COM"].duplicated().any():
        raise ValueError("Ambiguous COG municipality mapping")

    cog_mapping = dict(zip(df_cog_mapping["COM"], df_cog_mapping["COMPARENT"]))

    # Historical correspondences absent from COG 2025 (INSEE historical records)
    historical_mapping = {
        "12279": "12223",  # La Terrisse
        "38293": "38560",  # Panissage
        "85166": "85194",  # Olonne-sur-Mer
    }

    municipality_mapping = {**cog_mapping, **historical_mapping}

    invalid_targets = set(municipality_mapping.values()) - reference_communes

    if invalid_targets:
        raise ValueError(f"Mapping targets outside reference: {invalid_targets}")

    # Retain the additive mapping scenario validated against ODRÉ EPCI data.
    # Seven EPCI had residual differences (up to 0.25 MW); exact additivity
    # was not independently established for each historical code.
    df_solar_comm["code_insee"] = df_solar_comm["code_insee"].replace(
        municipality_mapping
    )
    df_solar_comm = df_solar_comm.groupby("code_insee", as_index=False).agg(
        puissance_solaire_mw=("puissance_solaire_mw", "sum")
    )

    power_after = df_solar_comm["puissance_solaire_mw"].sum()

    if abs(power_before - power_after) >= 1e-6:
        raise ValueError("Solar power not conserved during geographical harmonization")

    # Check geographical exclusions
    unmatched_solar = df_solar_comm.loc[
        ~df_solar_comm["code_insee"].isin(reference_communes)
    ]

    # Municipalities without an EPCI and Saint-Martin (outside target geography)
    expected_exclusions = {"22016", "29083", "29155", "85113", "97801"}

    unexpected_codes = set(unmatched_solar["code_insee"]) - expected_exclusions

    if unexpected_codes:
        raise ValueError(
            f"Unexpected unmatched solar codes: {sorted(unexpected_codes)}"
        )

    print("Date:", latest_date.date())
    print("Solar power before harmonization (MW):", power_before)
    print("Solar power after harmonization (MW):", power_after)
    print("Unmatched solar codes:", sorted(unmatched_solar["code_insee"]))
    print("Excluded solar power (MW):", unmatched_solar["puissance_solaire_mw"].sum())

    # Merge solar power with the territorial reference
    df_merged = df_epci.merge(
        df_solar_comm, on="code_insee", how="left", validate="many_to_one"
    )

    if args.commune:
        id_column = "code_insee"
        expected_ids = reference_communes
        output_dir = PROCESSED_DIR / "communes"

        # Keep one record per municipality.
        # For municipalities with multiple memberships, retain the
        # Métropole du Grand Paris population rather than the EPT population.
        multiple_memberships = df_merged.duplicated("code_insee", keep=False)

        df = df_merged.loc[
            ~multiple_memberships | df_merged["siren"].eq("200054781"),
            ["code_insee", "puissance_solaire_mw", "pop_mun_commune"],
        ].copy()

        df = df.rename(columns={"pop_mun_commune": "population"})

        # Per-capita indicators are undefined for uninhabited municipalities
        df["population"] = df["population"].where(df["population"] > 0)

        df = df.sort_values("code_insee")

    else:
        id_column = "id_epci"
        expected_ids = set(df_epci["siren"])
        output_dir = PROCESSED_DIR

        # Aggregate by EPCI/EPT, including the full municipal population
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

    df["puissance_solaire_w"] = df["puissance_solaire_mw"] * 1e6
    df["valeur_brute"] = df["puissance_solaire_w"] / df["population"]
    df["id_indicateur"] = indic
    df["annee"] = latest_date.year

    # Check output coverage against the selected geographical reference
    if df[id_column].duplicated().any() or set(df[id_column]) != expected_ids:
        raise ValueError("Invalid output territorial coverage")

    if (df["valeur_brute"] < 0).any():
        raise ValueError("Negative indicator values")

    print("Territories:", len(df))
    print("Missing indicator values:", df["valeur_brute"].isna().sum())
    print(df["valeur_brute"].describe())

    # Export standard Diag360 CSV
    output_columns = [id_column, "id_indicateur", "valeur_brute", "annee"]

    output_dir.mkdir(parents=True, exist_ok=True)

    save_output(df[output_columns], output_dir / indic)


if __name__ == "__main__":
    main()
