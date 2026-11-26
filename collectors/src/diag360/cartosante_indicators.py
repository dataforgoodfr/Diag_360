"""
Indicateurs APL (Accessibilité Potentielle Localisée) de Cartosanté, par EPCI.

i064  APL aux médecins généralistes de 65 ans et moins
i067  APL aux infirmiers de 65 ans et moins
i068  APL aux sage-femmes (de 65 ans et moins)
i069  APL aux chirurgiens-dentistes de 65 ans et moins

Source : Cartosanté (ANSES / Agence nationale de la cohésion des territoires)
API    : https://cartosante.atlasante.fr/api/v1/functions/download/stat
         nivgeo=epci&filter=last → dernier millésime disponible

Pour chaque indicateur : téléchargement XLSX → lecture (feuille "Data",
en-tête ligne 4) → jointure sur la liste des EPCIs → contrôle des
EPCIs manquants → export CSV dans data/processed.

Usage:
uv run diag360-cartosante              # les 4 indicateurs APL
uv run diag360-cartosante i064 i069    # une sélection

maj script : 19/11/2026
"""

import argparse
from dataclasses import dataclass
from logging import getLogger
from pathlib import Path

import pandas as pd
from diag360.paths import PROCESSED_DIR, RAW_DIR, ensure_dirs
from diag360.utils.checks import check_missing_epci
from diag360.utils.files import download_file, save_output
from diag360.utils.logger import configure_logging

logger = getLogger(__name__)

CARTOSANTE_URL = (
    "https://cartosante.atlasante.fr/api/v1/functions/download/stat"
    "?nivgeo=epci&filter=last&"
)


@dataclass(frozen=True)
class CartosanteIndicator:
    ident: str
    query: str  # paramètres API : dataset=…&indic=…
    column: str  # nom de la colonne APL dans l'export XLSX
    comment: str  # libellé / notes sur les codes

    @property
    def url(self) -> str:
        return f"{CARTOSANTE_URL}{self.query}"

    @property
    def filename(self) -> str:
        return f"{self.ident}_cartosante.xlsx"


INDICATORS: dict[str, CartosanteIndicator] = {
    ind.ident: ind
    for ind in [
        CartosanteIndicator(
            ident="i064",
            query="dataset=apl_mg&indic=apl_65",
            column="apl_65",
            comment="APL aux médecins généralistes de 65 ans et moins",
        ),
        CartosanteIndicator(
            ident="i067",
            query="dataset=apl_inf&indic=apl_65",
            column="apl_65",
            comment="APL aux infirmiers de 65 ans et moins",
        ),
        CartosanteIndicator(
            ident="i068",
            query="dataset=apl_sf&indic=apl_sf",
            column="apl_sf",
            comment="APL aux sage-femmes de 65 ans et moins",
        ),
        CartosanteIndicator(
            ident="i069",
            query="dataset=apl_cd&indic=apl_65",
            column="apl_65",
            comment="APL aux chirurgiens-dentistes de 65 ans et moins",
        ),
    ]
}


def process_indicator(
    ind: CartosanteIndicator,
    raw_dir: Path,
    processed_dir: Path,
) -> None:
    logger.info("\n=== %s : %s ===", ind.ident, ind.comment)

    xlsx_path = raw_dir / ind.filename
    download_file(ind.url, extract_to=raw_dir, filename=ind.filename)

    # L'en-tête réel des exports Cartosanté est sur la 5e ligne du fichier.
    df_src = pd.read_excel(xlsx_path, sheet_name="Data", header=4, dtype={"annee": str})
    logger.info(f"Fichier lu : {xlsx_path} avec {len(df_src)} lignes.")
    logger.debug("df_src.shape: %s", df_src.shape)
    logger.debug("Aperçu:\n%s", df_src.head())

    # Supprime siren avec ZZZZ (iles...)
    df_src = df_src[~df_src["codgeo"].str.endswith("ZZZZ")]

    df = df_src.rename(columns={"codgeo": "id_epci", ind.column: "valeur_brute"})
    df["id_indicateur"] = ind.ident
    df = df[["id_epci", "id_indicateur", "valeur_brute", "annee"]].sort_values(
        by="id_epci"
    )

    check_missing_epci(df)

    save_output(df, processed_dir / ind.ident)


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

    indicators = args.indicators or list(INDICATORS)

    ensure_dirs()

    configure_logging("DEBUG" if args.debug else "INFO")

    unknown = [i for i in indicators if i not in INDICATORS]
    if unknown:
        parser.error(f"Indicateurs inconnus : {sorted(unknown)}")

    for ident in indicators:
        ind = INDICATORS[ident]
        process_indicator(ind, RAW_DIR, PROCESSED_DIR)


if __name__ == "__main__":
    main()
