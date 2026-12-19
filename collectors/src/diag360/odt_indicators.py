"""
Indicateurs Observatoire des Territoires (https://www.observatoire-des-territoires.gouv.fr/)

i032	Part des logements en situation de sur-occupation
i035	Taux de résidences secondaires
i037	Taux d'évolution annuel du nombre de logements sociaux (RPLS) (%) 2019-2023
i038	Taux de logements vacants
i051	Part des déplacements domicile-travail en voiture
i052	Evolution de la part des déplacements domicile-travail en voiture (points de %) sur la période 2016-2022
i053	Distance moyenne entre le domicile et le tavail
i071	Part des forêts et milieux semi-naturels sur la surface totale du territoire
i084	Part des emplois de la sphère présentielle
i086	Indicateur de dépendance économique (taux d'actifs / taux d'inactifs)
i106	Evolution de la Surface Agricole Utile entre 2010 et 2020
i126    Part des ménages d'une seule personne
i127    Taux de pauvreté
i128    Part des jeunes non insérés
i129    Municipales - Taux de participation au 1er tour
i142    Taux de concentration de l'emploi
i156    Nombre de sites SEVESO sur le territoire
i157    Nombre de licenciés sportifs pour 100 habitants
i161    Indice de vieillissement

Source : Observatoire des Territoires
API    : https://www.observatoire-des-territoires.gouv.fr/outils/cartographie-interactive/api/v1/functions/GC_API_download.php?type=stat&nivgeo=epci_ept2026&dataset={dataset}&indic={indic}

Usage:
uv run diag360-odt --list            # liste tous les indicateurs
uv run diag360-odt                   # tous les indicateurs
uv run diag360-odt i032 i035         # une sélection

maj script : 18/12/2026
"""

import argparse
import sys
from dataclasses import dataclass
from logging import getLogger
from pathlib import Path

import pandas as pd
from diag360.paths import PROCESSED_DIR, RAW_DIR, ensure_dirs
from diag360.utils.checks import check_missing_epci
from diag360.utils.files import download_file, save_output
from diag360.utils.logger import configure_logging

logger = getLogger(__name__)

API_URL = "https://www.observatoire-des-territoires.gouv.fr/outils/cartographie-interactive/api/v1/functions/GC_API_download.php?type=stat&filter=last"


@dataclass(frozen=True, kw_only=True)
class OdtEntry:
    id_diag: str
    nivgeo: str = "epci_ept2026"
    dataset: str
    indic_odt: str
    sub_indic_col: str | None = None
    sub_indic_val: str | None = None
    type: str = "part"  # evol, part
    periode: str = "an"  # an, annee, periode
    year: int | None = None
    comment: str

    @property
    def url(self) -> str:
        return f"{API_URL}&nivgeo={self.nivgeo}&dataset={self.dataset}&indic={self.indic_odt}"

    @property
    def filename(self) -> str:
        return f"{self.id_diag}_{self.dataset}.xlsx"


INDICATORS: dict[str, OdtEntry] = {
    indic.id_diag: indic
    for indic in [
        OdtEntry(
            id_diag="i032",
            dataset="surocc_hstud",
            indic_odt="tx_hstu1p_surocc",
            comment="Part des logements en situation de sur-occupation",
        ),
        OdtEntry(
            id_diag="i035",
            dataset="insee_rp_logement",
            indic_odt="part_resid2",
            comment="Taux de résidences secondaires",
        ),
        OdtEntry(
            id_diag="i037",
            dataset="rpls_evol",
            indic_odt="tx_evol_rpls",
            type="evol",
            comment="Taux d'évolution annuel du nombre de logements sociaux (RPLS)",
        ),
        OdtEntry(
            id_diag="i038",
            dataset="insee_rp_logement",
            indic_odt="part_logt_vacant",
            comment="Taux de logements vacants",
        ),
        OdtEntry(
            id_diag="i051",
            dataset="insee_rp_emp_ratio",
            indic_odt="part_domtrav_voit",
            comment="Part des déplacements domicile-travail en voiture",
        ),
        OdtEntry(
            id_diag="i052",
            dataset="parts_modales_evol",
            indic_odt="parts_modales_evol",
            sub_indic_col="part_modale",
            sub_indic_val="ACTOCC15P_VOITURE",
            type="evol",
            comment="Evolution de la part des déplacements domicile-travail en voiture (points de %) sur la période",
        ),
        OdtEntry(
            id_diag="i053",
            nivgeo="epci2026",
            dataset="mob_domtrav_sexe",
            indic_odt="dist_moy_domtrav_sexe",
            sub_indic_col="sexe",
            sub_indic_val="T",
            type="dist",
            year=2023,
            comment="Distance moyenne entre le domicile et le travail",
        ),
        # 1 Territoires artificialisés
        # 2 Territoires agricoles
        # 3 Forêts et milieux semi-naturels
        # 4 Zones humides
        # 5 Surfaces en eau
        OdtEntry(
            id_diag="i071",
            dataset="occup_sol",
            indic_odt="p_surf_occup_sol",
            sub_indic_col="type_sol",
            sub_indic_val="3",
            comment="Part des forêts et milieux semi-naturels sur la surface totale du territoire",
        ),
        OdtEntry(
            id_diag="i084",
            dataset="emp_sphere",
            indic_odt="part_sphere",
            sub_indic_col="sphere",
            sub_indic_val="presentielle",
            comment="Part des emplois de la sphère présentielle",
        ),
        OdtEntry(
            id_diag="i086",
            dataset="insee_rp_str_pop",
            indic_odt="tx_dep_eco",
            comment="Indicateur de dépendance économique",
        ),
        OdtEntry(
            id_diag="i106",
            dataset="agri",
            indic_odt="evol_sau",
            type="evol",
            comment="Evolution de la Surface Agricole Utile entre 2010 et 2020",
        ),
        OdtEntry(
            id_diag="i126",
            dataset="insee_rp_menages",
            indic_odt="part_menpseul",
            comment="Part des ménages d'une seule personne",
        ),
        OdtEntry(
            id_diag="i127",
            dataset="filosofi",
            indic_odt="tx_pauv_60_23",
            comment="Taux de pauvreté",
        ),
        OdtEntry(
            id_diag="i128",
            dataset="insee_rp_emp_ratio",
            indic_odt="part_non_inseres",
            comment="Part des jeunes non insérés",
        ),
        OdtEntry(
            id_diag="i129",
            dataset="election_mun",
            indic_odt="tx_part_elec_mun",
            comment="Municipales - Taux de participation au 1er tour",
        ),
        OdtEntry(
            id_diag="i142",
            dataset="insee_rp_emp_ratio",
            indic_odt="ind_concentr_emp",
            comment="Taux de concentration de l'emploi",
        ),
        OdtEntry(
            id_diag="i156",
            dataset="seveso",
            indic_odt="nb_seveso",
            sub_indic_col="risque_ind",
            sub_indic_val="seveso_tot",
            type="nb",
            comment="Nombre de sites SEVESO sur le territoire",
        ),
        OdtEntry(
            id_diag="i157",
            dataset="licsport",
            indic_odt="p_licsport",
            comment="Nombre de licenciés sportifs pour 100 habitants",
        ),
        OdtEntry(
            id_diag="i161",
            dataset="insee_rp_str_pop",
            indic_odt="ind_vieillist",
            comment="Indice de vieillissement",
        ),
    ]
}


def process_indicator(
    indic: OdtEntry,
    raw_dir: Path,
    processed_dir: Path,
) -> None:
    logger.info("\n=== %s : %s ===", indic.id_diag, indic.comment)

    xlsx_path = raw_dir / indic.filename
    if indic.id_diag == "i053":
        url = "https://www.observatoire-des-territoires.gouv.fr/outils/cartographie-interactive/api/v1/functions/GC_API_download.php?type=stat&nivgeo=epci2026&dataset=mob_domtrav_sexe&indic=dist_moy_domtrav_sexe"
    else:
        url = indic.url

    download_file(url, extract_to=raw_dir, filename=indic.filename)

    # L'en-tête des exports est sur la 5e ligne du fichier.
    df_src = pd.read_excel(
        xlsx_path,
        sheet_name="Data",
        header=4,
        dtype={
            "codgeo": str,
            indic.indic_odt: str,
            indic.periode: str,
            indic.sub_indic_col: str,
        },
    ).dropna()
    logger.info(f"Fichier lu : {xlsx_path} avec {len(df_src)} lignes.")
    logger.debug("df_src.shape: %s", df_src.shape)
    logger.debug("Aperçu:\n%s", df_src.head())

    df = df_src.rename(
        columns={
            "codgeo": "id_epci",
            indic.indic_odt: "valeur_brute",
        }
    )
    if indic.year is None:
        df = df.rename(
            columns={
                indic.periode: "annee",
            }
        )
    else:
        df["annee"] = indic.year

    print(df.head())

    if indic.sub_indic_col is not None:
        df = df[(df[indic.sub_indic_col] == indic.sub_indic_val)].copy()

    df["id_indicateur"] = indic.id_diag
    if any(df["annee"].astype(str).str.len() > 4):
        df["annee"] = df["annee"].str.split("-").str.get(1)

    df = df[["id_epci", "id_indicateur", "valeur_brute", "annee"]].sort_values(
        by="id_epci"
    )

    check_missing_epci(df)

    save_output(df, processed_dir / indic.id_diag)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Indicateurs Observatoire des Territoires par EPCI (scraping API)"
    )
    parser.add_argument(
        "--debug",
        "-d",
        action="store_true",
        default=False,
        help="Enable the debug mode",
    )
    parser.add_argument(
        "indicators",
        nargs="*",
        help="ex. i037 i038 (défaut : tous les indicateurs)",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        default=False,
        help="List all the indicators for the resource",
    )
    args = parser.parse_args(argv)

    indicators = args.indicators or list(INDICATORS)
    if args.list:
        print(len(indicators), "indicateurs dans cette resource:")
        [
            print(
                INDICATORS[indic].id_diag
                + "\t"
                + INDICATORS[indic].comment
                + "\t"
                + INDICATORS[indic].url
            )
            for indic in indicators
        ]
        sys.exit()

    ensure_dirs()
    raw_dir = RAW_DIR / "observatoire_des_territoires"
    raw_dir.mkdir(parents=True, exist_ok=True)

    configure_logging("DEBUG" if args.debug else "INFO")

    unknown = [i for i in indicators if i not in INDICATORS]
    if unknown:
        parser.error(f"Indicateurs inconnus : {sorted(unknown)}")

    for ident in indicators:
        ind = INDICATORS[ident]
        process_indicator(ind, raw_dir, PROCESSED_DIR)


if __name__ == "__main__":
    main()
