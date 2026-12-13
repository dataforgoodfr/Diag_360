"""
Indicateurs territoriaux issus des données ODDetT.

i167 - Part du territoire en zone protégée sous protection forte (%).

Source : ODDetT / INSEE
https://oddett.lab.sspcloud.fr/app_direct/dealapp/
https://www.insee.fr/fr/statistiques/4505239

Méthodologie :
- Surface sous protection forte (ha) : i105a, millésime 2019.
- Surface totale (km²) : i093c, millésime 2021.
- EPCI : données directement disponibles à cette échelle.
- EPT et Paris : agrégation des surfaces communales.
- Aucune imputation des valeurs manquantes.

Usage :
    uv run diag360-oddett
    uv run diag360-oddett i167
    uv run diag360-oddett i167 -d
"""

import argparse
import shutil
import zipfile
from logging import getLogger
from pathlib import Path

import pandas as pd
from diag360.paths import PROCESSED_DIR, RAW_DIR, ensure_dirs
from diag360.utils.checks import check_missing_epci
from diag360.utils.files import download_file, save_output
from diag360.utils.logger import configure_logging

logger = getLogger(__name__)

ODD_URL = "https://www.insee.fr/fr/statistiques/fichier/4505239/ODD_CSV.zip"

ODD_ARCHIVE = "ODD_CSV.zip"
COMM_ARCHIVE = "ODD_COM.zip"

EPCI_FILE = "ODD_EPCI.csv"
COMM_FILE = "ODD_COM_11.csv"
REFERENCE_FILE = "epci_membres.csv"

# Le millésime 2019 est volontairement figé : selon les informations
# communiquées par le SDES, les prochaines versions de l'indicateur
#  ne seront plus disponibles qu'à l'échelle départementale.
#
# La surface totale est issue du millésime 2021, faute de données
# disponibles pour 2019 dans la source ODDetT.
PROTECTION_YEAR = 2019
SURFACE_YEAR = 2021

INDICATORS = {
    "i167": "Part du territoire en zone protégée sous protection forte",
}


def extract_member(
    archive_path: Path,
    filename: str,
    destination: Path,
) -> None:
    """Extrait uniquement le fichier demandé depuis une archive ZIP."""

    if destination.exists():
        return

    with zipfile.ZipFile(archive_path) as archive:
        members = [name for name in archive.namelist() if Path(name).name == filename]

        if len(members) != 1:
            raise ValueError(
                f"{filename} : {len(members)} fichiers trouvés "
                f"dans {archive_path.name}, un seul attendu."
            )

        temporary = destination.with_suffix(destination.suffix + ".part")

        try:
            with archive.open(members[0]) as source, temporary.open("wb") as target:
                shutil.copyfileobj(source, target)

            temporary.replace(destination)

        finally:
            temporary.unlink(missing_ok=True)

    logger.info("Fichier extrait : %s", destination)


def ensure_oddett_data() -> None:
    """Télécharge et extrait uniquement les données nécessaires."""

    epci_path = RAW_DIR / EPCI_FILE
    comm_path = RAW_DIR / COMM_FILE
    comm_archive = RAW_DIR / COMM_ARCHIVE
    archive_path = RAW_DIR / ODD_ARCHIVE

    if epci_path.exists() and comm_path.exists():
        logger.info("Données ODDetT déjà disponibles.")
        return

    if not epci_path.exists() or (not comm_path.exists() and not comm_archive.exists()):
        download_file(
            ODD_URL,
            extract_to=str(RAW_DIR),
            filename=ODD_ARCHIVE,
        )

    if not epci_path.exists():
        extract_member(
            archive_path,
            EPCI_FILE,
            epci_path,
        )

    if not comm_path.exists():
        if not comm_archive.exists():
            extract_member(
                archive_path,
                COMM_ARCHIVE,
                comm_archive,
            )

        extract_member(
            comm_archive,
            COMM_FILE,
            comm_path,
        )


def load_reference() -> pd.DataFrame:
    """Charge le référentiel territorial Diag360."""

    path = RAW_DIR / REFERENCE_FILE

    ref = pd.read_csv(
        path,
        dtype={
            "code_insee": str,
            "siren": str,
        },
        usecols=[
            "code_insee",
            "siren",
            "epci_type",
        ],
    )

    if ref[["code_insee", "siren"]].isna().any().any():
        raise ValueError("Identifiants géographiques manquants dans le référentiel.")

    logger.info(
        "Référentiel : %d territoires distincts.",
        ref["siren"].nunique(),
    )

    return ref


def load_ept_mapping(ref: pd.DataFrame) -> pd.DataFrame:
    """Sélectionne les communes des EPT et Paris."""

    mapping = ref.loc[
        (ref["epci_type"] == "EPT") | (ref["siren"] == "75056"),
        ["code_insee", "siren"],
    ].drop_duplicates()

    if mapping.empty:
        raise ValueError("Aucune commune EPT ou Paris dans le référentiel.")

    if mapping["code_insee"].duplicated().any():
        raise ValueError("Certaines communes sont associées à plusieurs EPT.")

    logger.info(
        "EPT et Paris : %d communes, %d territoires.",
        len(mapping),
        mapping["siren"].nunique(),
    )

    return mapping


def load_oddett_data(path: Path) -> pd.DataFrame:
    """Charge uniquement les variables nécessaires à i167."""

    df = pd.read_csv(
        path,
        sep=";",
        encoding="latin1",
        dtype={
            "codgeo": str,
            "no_indic": str,
            "variable": str,
            "sous_champ": str,
        },
        usecols=[
            "codgeo",
            "no_indic",
            "variable",
            "sous_champ",
            f"A{PROTECTION_YEAR}",
            f"A{SURFACE_YEAR}",
        ],
        low_memory=False,
    )

    df = df.loc[
        (df["codgeo"] != "ZZZZZZZZZ") & df["variable"].isin(["surf_prot", "surface"])
    ].copy()

    logger.info(
        "%s : %d lignes sélectionnées.",
        path.name,
        len(df),
    )

    return df


def extract_series(
    df: pd.DataFrame,
    source_id: str,
    variable: str,
    year: int,
    output_name: str,
    sous_champ: str | None = None,
) -> pd.DataFrame:
    """Extrait une série ODDetT et vérifie son unicité."""

    mask = (df["no_indic"] == source_id) & (df["variable"] == variable)

    if sous_champ is not None:
        mask &= df["sous_champ"] == sous_champ
    else:
        mask &= df["sous_champ"].isna()

    year_column = f"A{year}"

    result = df.loc[
        mask,
        ["codgeo", year_column],
    ].copy()

    if result.empty:
        raise ValueError(
            f"Série ODDetT absente : {source_id}, {variable}, {sous_champ}, {year}."
        )

    result = result.rename(columns={year_column: output_name})

    if result["codgeo"].isna().any():
        raise ValueError(f"Identifiants manquants dans {output_name}.")

    if result["codgeo"].duplicated().any():
        raise ValueError(f"Doublons géographiques dans {output_name}.")

    original = result[output_name]

    values = pd.to_numeric(
        original,
        errors="coerce",
    )

    invalid = original.notna() & values.isna()

    if invalid.any():
        raise ValueError(
            f"Valeurs non numériques dans {output_name} : "
            f"{original.loc[invalid].unique().tolist()}"
        )

    if (values < 0).any():
        raise ValueError(f"Valeurs négatives dans {output_name}.")

    if values.isin([float("inf"), float("-inf")]).any():
        raise ValueError(f"Valeurs infinies dans {output_name}.")

    if not values.notna().any():
        raise ValueError(
            f"Aucune valeur disponible pour {output_name} au millésime {year}."
        )

    result[output_name] = values

    logger.debug(
        "%s (%d) : %d valeurs, %d manquantes.",
        output_name,
        year,
        values.notna().sum(),
        values.isna().sum(),
    )

    return result


def aggregate_ept(
    series: pd.DataFrame,
    mapping: pd.DataFrame,
    value_column: str,
) -> pd.DataFrame:
    """
    Agrège une surface communale au niveau des EPT.

    Si une commune est manquante, la surface agrégée
    du territoire reste manquante.
    """

    merged = mapping.merge(
        series,
        left_on="code_insee",
        right_on="codgeo",
        how="left",
        validate="one_to_one",
    )

    missing = merged[value_column].isna()

    if missing.any():
        logger.warning(
            "%s : communes EPT sans valeur : %s",
            value_column,
            merged.loc[missing, "code_insee"].tolist(),
        )

    result = (
        merged.groupby("siren")[value_column]
        .agg(lambda values: values.sum(min_count=len(values)))
        .reset_index()
        .rename(columns={"siren": "id_epci"})
    )

    return result


def build_territorial_series(
    odd_epci: pd.DataFrame,
    odd_comm: pd.DataFrame,
    mapping: pd.DataFrame,
    source_id: str,
    variable: str,
    year: int,
    output_name: str,
    sous_champ: str | None = None,
) -> pd.DataFrame:
    """Combine les données directes EPCI et les EPT agrégés."""

    epci = extract_series(
        odd_epci,
        source_id,
        variable,
        year,
        output_name,
        sous_champ,
    ).rename(columns={"codgeo": "id_epci"})

    comm = extract_series(
        odd_comm,
        source_id,
        variable,
        year,
        output_name,
        sous_champ,
    )

    ept = aggregate_ept(
        comm,
        mapping,
        output_name,
    )

    # Les EPT et Paris sont calculés exclusivement
    # à partir des données communales.
    epci = epci.loc[~epci["id_epci"].isin(mapping["siren"])]

    result = pd.concat(
        [epci, ept],
        ignore_index=True,
    )

    if result["id_epci"].duplicated().any():
        raise ValueError(f"Doublons territoriaux dans {output_name}.")

    return result


def compute_i167(
    odd_epci: pd.DataFrame,
    odd_comm: pd.DataFrame,
    ref: pd.DataFrame,
) -> pd.DataFrame:
    """Calcule la part du territoire sous protection forte."""

    mapping = load_ept_mapping(ref)

    protected = build_territorial_series(
        odd_epci,
        odd_comm,
        mapping,
        source_id="i105a",
        variable="surf_prot",
        year=PROTECTION_YEAR,
        output_name="surface_protegee_ha",
        sous_champ="for_pro",
    )

    total = build_territorial_series(
        odd_epci,
        odd_comm,
        mapping,
        source_id="i093c",
        variable="surface",
        year=SURFACE_YEAR,
        output_name="surface_totale_km2",
    )

    expected = ref[["siren"]].drop_duplicates().rename(columns={"siren": "id_epci"})

    for label, series in [
        ("Surface protégée", protected),
        ("Surface totale", total),
    ]:
        unexpected = set(series["id_epci"]) - set(expected["id_epci"])

        if unexpected:
            logger.warning(
                "%s : territoires hors référentiel : %s",
                label,
                sorted(unexpected),
            )

    df = expected.merge(
        protected,
        on="id_epci",
        how="left",
        validate="one_to_one",
    )

    df = df.merge(
        total,
        on="id_epci",
        how="left",
        validate="one_to_one",
    )

    invalid_surface = df["surface_totale_km2"].notna() & (df["surface_totale_km2"] <= 0)

    if invalid_surface.any():
        raise ValueError(
            "Surfaces totales nulles ou négatives : "
            f"{df.loc[invalid_surface, 'id_epci'].tolist()}"
        )

    df["surface_totale_ha"] = df["surface_totale_km2"] * 100

    df["valeur_brute"] = df["surface_protegee_ha"] / df["surface_totale_ha"] * 100

    df["id_indicateur"] = "i167"
    df["annee"] = PROTECTION_YEAR

    result = (
        df[
            [
                "id_epci",
                "id_indicateur",
                "valeur_brute",
                "annee",
            ]
        ]
        .sort_values("id_epci")
        .reset_index(drop=True)
    )

    return result


def validate_i167(df: pd.DataFrame) -> None:
    """Contrôle la qualité du résultat avant export."""

    if df["id_epci"].duplicated().any():
        raise ValueError("Doublons dans i167.")

    invalid = df["valeur_brute"].notna() & ~df["valeur_brute"].between(0, 100)

    if invalid.any():
        raise ValueError(
            f"Valeurs hors de [0, 100] : {df.loc[invalid, 'id_epci'].tolist()}"
        )

    if not df["valeur_brute"].notna().any():
        raise ValueError("Aucune valeur exploitable pour i167.")

    # Contrôle des identifiants territoriaux.
    check_missing_epci(df)

    # Contrôle distinct des valeurs effectivement disponibles.
    missing = df["valeur_brute"].isna()

    if missing.any():
        logger.warning(
            "i167 : %d territoires sans valeur : %s",
            missing.sum(),
            df.loc[missing, "id_epci"].tolist(),
        )

    logger.info("i167 : %d territoires.", len(df))

    logger.info(
        "Valeurs disponibles : %d (%.2f %%).",
        (~missing).sum(),
        (~missing).mean() * 100,
    )

    logger.info(
        "Valeurs nulles : %d.",
        (df["valeur_brute"] == 0).sum(),
    )

    logger.debug(
        "Statistiques i167 :\n%s",
        df["valeur_brute"].describe(),
    )


def main(argv: list[str] | None = None) -> None:
    """Point d'entrée du collecteur ODDetT."""

    parser = argparse.ArgumentParser(description="Indicateurs territoriaux ODDetT")

    parser.add_argument(
        "indicators",
        nargs="*",
        help="Indicateurs à produire (défaut : tous)",
    )

    parser.add_argument(
        "--debug",
        "-d",
        action="store_true",
        help="Activer le mode debug",
    )

    args = parser.parse_args(argv)

    unknown = set(args.indicators) - set(INDICATORS)

    if unknown:
        parser.error(f"Indicateurs inconnus : {sorted(unknown)}")

    configure_logging("DEBUG" if args.debug else "INFO")

    ensure_dirs()

    ref = load_reference()

    ensure_oddett_data()

    odd_epci = load_oddett_data(RAW_DIR / EPCI_FILE)
    odd_comm = load_oddett_data(RAW_DIR / COMM_FILE)

    df = compute_i167(
        odd_epci,
        odd_comm,
        ref,
    )

    validate_i167(df)

    save_output(
        df,
        PROCESSED_DIR / "i167",
    )


if __name__ == "__main__":
    main()
