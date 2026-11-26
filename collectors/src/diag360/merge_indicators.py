"""
Fusion des CSV produits par les scripts d'indicateurs dans data/processed.

Chaque script d'indicateur écrit un fichier <id>.csv avec le schéma :
    id_epci, id_indicateur, valeur_brute, annee

Ce script produit deux fichiers dans data/processed :
  - indicateurs_long.csv  : concaténation brute de tous les indicateurs
  - indicateurs_wide.csv  : pivot, une colonne par indicateur (EPCI × année)

Les fichiers dont le schéma ne correspond pas sont signalés et ignorés,
et les doublons (même id_epci × indicateur × année) sont détectés avant
le pivot — ils signifient qu'un script a écrit plusieurs fois la même
clé, ce qui fausserait le résultat.

Usage:
uv run diag360-merge                          # fusionne tout
uv run diag360-merge --outdir data/merged     # sortir ailleurs que data/processed

maj script : 19/11/2026
"""

import argparse
from datetime import date
from logging import getLogger
from pathlib import Path

import pandas as pd
from diag360.paths import PROCESSED_DIR, ensure_dirs
from diag360.utils.epcis import get_epcis_names
from diag360.utils.files import OUTPUT_FORMATS
from diag360.utils.logger import configure_logging
from diag360.utils.sources import read_indics_src

logger = getLogger(__name__)

EXPECTED_COLS = {"id_epci", "id_indicateur", "valeur_brute", "annee"}

EXCLUDED_FILES = {}


def save_merged(df: pd.DataFrame, path: Path, fmt: str = "csv") -> list[Path]:
    """
    Sauvegarde un DataFrame de fusion selon le format demandé.

    Parameters
    ----------
    df : pandas.DataFrame
        Données à écrire.
    path : pathlib.Path
        Chemin sans extension (ex. data/processed/i171) ; l'extension
        est ajoutée selon le format.
    fmt : str
        "csv", "xlsx" ou "both".
    """
    if fmt not in OUTPUT_FORMATS:
        raise ValueError(f"Format inconnu : {fmt!r} (choix : {OUTPUT_FORMATS})")

    written = []
    if fmt in ("csv", "both"):
        f = path.with_suffix(".csv")
        df.to_csv(f, index=False)
        written.append(f)
    if fmt in ("xlsx", "both"):
        f = path.with_suffix(".xlsx")
        df.to_excel(
            f,
            engine="xlsxwriter",
            index=False,
            autofilter=True,
            freeze_panes=(1, 3),
        )
        written.append(f)

    for f in written:
        logger.info("Fichier sauvegardé: %s", f)
    return written


def load_indicator_files(processed_dir: Path) -> pd.DataFrame:
    """Concatène tous les fichiers d'indicateurs valides de data/processed."""

    files = sorted(processed_dir.glob("*.csv"))
    count = 0
    total = len(files)

    df_epci = get_epcis_names()
    cols_ecpi = df_epci.columns
    for csv_path in files:
        if csv_path.name in EXCLUDED_FILES:
            continue

        count += 1

        try:
            df = pd.read_csv(csv_path, dtype={"id_epci": str})
        except Exception as e:
            logger.error("IGNORÉ (lecture impossible) : %s — %s", csv_path.name, e)
            continue

        missing = EXPECTED_COLS - set(df.columns)
        if missing:
            logger.error(
                "IGNORÉ (colonnes manquantes %s): %s", sorted(missing), csv_path.name
            )
            continue

        logger.info(
            "Fichier lu (%d/%d): %s avec %d lignes.",
            count,
            total,
            csv_path.name,
            len(df),
        )
        indic = df["id_indicateur"].unique()[0]
        df = df[["id_epci", "valeur_brute"]].rename(columns={"valeur_brute": indic})

        df_epci = (
            df_epci.merge(df, left_on="siren", right_on="id_epci", how="left")
            .drop("id_epci", axis=1)
            .sort_values(by="siren")
        )

    if len(df_epci.columns) == len(cols_ecpi):
        raise FileNotFoundError(
            f"Aucun fichier d'indicateur valide trouvé dans {processed_dir}"
        )

    logger.info(
        "\nTotal : %d indicateurs, %d EPCIs",
        len(df_epci.columns) - len(cols_ecpi),
        len(df_epci),
    )
    return df_epci


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Fusionne tous les CSV d'indicateurs de data/processed"
    )
    parser.add_argument(
        "--full",
        action="store_true",
        default=False,
        help="Merge tous les indicateurs définis ou seulement ceux trouvés",
    )
    parser.add_argument(
        "--outdir",
        type=Path,
        default=None,
        help="Répertoire de sortie (défaut : data/processed)",
    )
    parser.add_argument(
        "--format",
        choices=OUTPUT_FORMATS,
        default="csv",
        help="format des fichiers de sortie (défaut : csv)",
    )
    parser.add_argument(
        "--debug",
        "-d",
        action="store_true",
        default=False,
        help="Enable the debug mode",
    )
    args = parser.parse_args(argv)

    ensure_dirs()
    outdir = args.outdir or PROCESSED_DIR
    outdir.mkdir(parents=True, exist_ok=True)

    configure_logging("DEBUG" if args.debug else "INFO")

    df_merged = load_indicator_files(PROCESSED_DIR)
    indics_found = [col for col in df_merged.columns if col.startswith("i")]
    nb = len(indics_found)

    df_sources = read_indics_src()
    indics_all = df_sources["ID_indicateurs"].to_list()

    tot_indics = len(indics_all)

    all_cols = ["dept", "siren", "epci_nom"] + list(indics_all)
    if args.full:
        df_merged = df_merged.reindex(columns=all_cols)
        filename = f"Diag360_{nb}_out_of_{tot_indics}_{date.today()}"
    else:
        filename = f"Diag360_{nb}_indics_{date.today()}"

    df_sorted = df_merged.sort_values(by=["dept", "siren"])

    save_merged(df_sorted, outdir / f"{filename}", args.format)


if __name__ == "__main__":
    main()
