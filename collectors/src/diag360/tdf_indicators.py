"""
Indicateurs Territoires du futur (territoiresaufutur.org), par EPCI.

i034  Taux de précarité énergétique liée au logement (%)
i043  Part des logements "passoires énergétiques" (F/G) (%)
i044  Part des résidences principales chauffées au gaz ou au fioul (%)
      = i044f (gaz) + i044g (fioul)
i049  Taux de précarité énergétique mobilité (%)
i054  Part du parc automobile local électrifié (%)
i085  Part des emplois jugés "à risque" (transformation bas-carbone) (%)
i108  Accessibilité théorique aux commerces alimentaires à vélo (%)
      = 100 - i108
i110  Évolution des actifs agricoles en 10 ans (2011–2022) (%)
      = i110a / (i110b − i110a) × 100

https://territoiresaufutur.org/carte?indicator=part_precarite_logement&scale=epci
https://territoiresaufutur.org/carte?indicator=chauffage_logement_fossile&scale=epci
https://territoiresaufutur.org/carte?indicator=part_precarite_carburant&scale=epci
https://territoiresaufutur.org/carte?indicator=voitures_electriques&scale=epci
https://territoiresaufutur.org/carte?indicator=fragilisation_emploi_local&scale=epci
https://territoiresaufutur.org/carte?indicator=trajet_alimentaire_motorise&scale=epci
https://territoiresaufutur.org/carte?indicator=etp_agricole&scale=epci

Source : Territoires du futur
API    : GET https://territoiresaufutur.org/api/epcis/{siren}

Extraction SANS index positionnel : chaque valeur est repérée par le
"code" du bloc "vulnerabilites" (stable) puis, dans le bloc, par le
"type" de l'indicateur ("rate" = fraction → ×100, "number" = brut) et
un extrait du "title". Toute donnée non retrouvée est tracée en warning
et écrite à None — jamais de valeur mal attribuée.

Usage:
uv run diag360-tdf                   # tous les indicateurs
uv run diag360-tdf i034 i108         # une sélection
uv run diag360-tdf -n 5 i034 i108    # les 5 premiers EPCIs (test)

maj script : 25/11/2026
"""

import argparse
import json
import time
import unicodedata
import urllib.request
from dataclasses import dataclass
from logging import getLogger

import pandas as pd
from diag360.paths import PROCESSED_DIR, RAW_DIR, ensure_dirs
from diag360.utils.checks import check_missing_epci
from diag360.utils.epcis import get_list_siren
from diag360.utils.files import save_output
from diag360.utils.logger import configure_logging

logger = getLogger(__name__)

API_URL = "https://territoiresaufutur.org/api/epcis/{siren}"
PAUSE_EVERY = 50  # pauses de courtoisie toutes les N requêtes
PAUSE_SECONDS = 5


def _fold(text: str) -> str:
    """Minuscules sans accents, pour comparaison robuste des titres."""
    return (
        unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    )


@dataclass(frozen=True)
class TdfEntry:
    """Repérage d'un indicateur dans la réponse API, sans position.

    vuln_code   : champ "code" du bloc vulnerabilites
    title_token : substring (ascii-minuscule) du "title" de l'indicateur
    itype       : "rate" (fraction, publié ×100) ou "number" (brut)
    """

    id_diag: str
    vuln_code: str
    title_token: str
    itype: str


ENTRIES: list[TdfEntry] = [
    TdfEntry(
        "i034",
        "precariteEnergetiqueLogement",
        "precarite energetique liee au logement",
        "rate",
    ),
    TdfEntry(
        "i043",
        "passoiresThermiques",
        "passoires energetiques parmi les logements",
        "rate",
    ),
    TdfEntry("i044f", "chauffageEnergieFossile", "chauffees au gaz", "rate"),
    TdfEntry("i044g", "chauffageEnergieFossile", "chauffees au fioul", "rate"),
    TdfEntry("i049", "precariteEnergetiqueCarburant", "cout des carburants", "rate"),
    TdfEntry("i054", "voituresElectriques", "electrifie", "rate"),
    TdfEntry("i085", "emploisCarbones", "d'emplois dans des secteurs", "rate"),
    TdfEntry("i108", "dependanceVoitureAlimentation", "commerces alimentaires", "rate"),
    TdfEntry(
        "i110a", "diminutionEffectifsAgricoles", "equivalent temps plein", "number"
    ),
    TdfEntry(
        "i110b",
        "diminutionEffectifsAgricoles",
        "agriculteurs exploitants sur le territoire",
        "number",
    ),
]


def extract_value(data: dict, entry: TdfEntry) -> tuple[float, int]:
    """
    Retourne (valeur_scalée, année) ; lève LookupError si introuvable.

    Repérage : bloc par son "code", indicateur par (title_token, itype).
    Le facteur ×100 est dérivé du type ("rate" = fraction publiée).
    """
    blocks = [
        v for v in data.get("vulnerabilites", []) if v.get("code") == entry.vuln_code
    ]
    if not blocks:
        raise LookupError(f"bloc {entry.vuln_code!r} absent")

    candidates = [
        ind
        for ind in blocks[0].get("indicators", [])
        if entry.title_token in _fold(ind.get("title", ""))
        and ind.get("type") == entry.itype
    ]
    if not candidates:
        raise LookupError(
            f"aucun indicateur ({entry.title_token!r}, type={entry.itype}) "
            f"dans {entry.vuln_code!r}"
        )
    if len(candidates) > 1:
        raise LookupError(
            f"plusieurs indicateurs correspondent à ({entry.title_token!r}, "
            f"type={entry.itype}) dans {entry.vuln_code!r} — resserrez title_token"
        )

    ind = candidates[0]
    value = ind["value"]
    if entry.itype == "rate":
        value = value * 100
    return value, int(ind["source"]["year"])


# Indicateurs composés (composants déjà en % / unités brutes).
COMPUTED: dict[str, callable] = {
    "i044": lambda p: p["i044f"] + p["i044g"],
    "i110": lambda p: p["i110a"] / (p["i110b"] - p["i110a"]) * 100,
}

FINAL_IDS = ["i034", "i043", "i044", "i049", "i054", "i085", "i108", "i110"]


def fetch_epci(siren: str) -> dict:
    """Interroge l'API pour un EPCI et retourne le JSON (lève sur échec HTTP)."""
    with urllib.request.urlopen(API_URL.format(siren=siren)) as response:
        data = json.loads(response.read())
    return data


def scrape_all_epcis(sirens: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Scrape tous les SIRENs. Retourne (valeurs brutes, statuts).

    Une erreur sur un EPCI produit des lignes vides (pas d'exception
    bloquante) et un statut ERROR tracé — jamais d'échec silencieux.
    """
    records: list[dict] = []
    statuses: list[dict] = []

    for count, siren in enumerate(sirens, start=1):
        logger.info("Requête %d/%d : %s", count, len(sirens), siren)
        if count % PAUSE_EVERY == 0:
            time.sleep(PAUSE_SECONDS)

        try:
            data = fetch_epci(siren)
            for entry in ENTRIES:
                try:
                    value, year = extract_value(data, entry)
                except LookupError as e:
                    logger.warning("%s : %s — valeur à None", siren, e)
                    value, year = None, None
                records.append(
                    {
                        "id_epci": siren,
                        "id_indicateur": entry.id_diag,
                        "valeur_brute": value,
                        "annee": year,
                    }
                )
            statuses.append({"siren": siren, "data": "OK"})
        except Exception as e:
            logger.error("Échec API pour %s : %s", siren, e)
            statuses.append({"siren": siren, "data": "ERROR"})
            for entry in ENTRIES:
                records.append(
                    {
                        "id_epci": siren,
                        "id_indicateur": entry.id_diag,
                        "valeur_brute": None,
                        "annee": None,
                    }
                )

    return pd.DataFrame(records), pd.DataFrame(statuses)


def build_final_indicators(df_raw: pd.DataFrame) -> pd.DataFrame:
    """Combine les composants et retourne les 8 indicateurs finaux (schéma standard)."""
    pivot = df_raw.pivot(
        index="id_epci", columns="id_indicateur", values="valeur_brute"
    )
    save_output(pivot, RAW_DIR / "tdf_pivot", index=True)

    frames = []
    for ident in FINAL_IDS:
        if ident in COMPUTED:
            vals = COMPUTED[ident](pivot)
            # Millésime : celui du premier composant disponible
            comp = "i044f" if ident == "i044" else "i110a"
            year = int(
                df_raw.loc[df_raw["id_indicateur"] == comp, "annee"].dropna().iloc[0]
            )
        else:
            vals = pivot[ident]
            if ident == "i108":
                vals = 100 - vals
            year = int(
                df_raw.loc[df_raw["id_indicateur"] == ident, "annee"].dropna().iloc[0]
            )

        df = pd.DataFrame({"id_epci": vals.index, "valeur_brute": vals.values})
        df["id_indicateur"] = ident
        df["annee"] = year
        frames.append(df)

    return pd.concat(frames, ignore_index=True).sort_values(["id_epci"])


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Indicateurs Territoires du futur par EPCI (scraping API)"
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
        help="ex. i034 i044 (défaut : tous les indicateurs finaux)",
    )
    parser.add_argument(
        "-n",
        type=int,
        help="number of siren to do (for testing purpose)",
    )
    args = parser.parse_args(argv)

    ensure_dirs()
    configure_logging("DEBUG" if args.debug else "INFO")

    unknown = set(args.indicators) - set(FINAL_IDS)
    if unknown:
        parser.error(f"Indicateurs inconnus : {sorted(unknown)}")

    epcis = get_list_siren()

    if args.n and args.n < len(epcis):
        epcis = epcis[0 : args.n]
        logger.info("Taking only the first %d EPCIs: %s", args.n, epcis)

    df_raw, status = scrape_all_epcis(epcis)

    save_output(status, RAW_DIR / "tdf_status")
    save_output(df_raw, RAW_DIR / "tdf_long")

    df = build_final_indicators(df_raw)
    to_save = (
        df if not args.indicators else df[df["id_indicateur"].isin(args.indicators)]
    )

    for ident, group in to_save.groupby("id_indicateur"):
        df_group = group[["id_epci", "id_indicateur", "valeur_brute", "annee"]]
        save_output(df_group, PROCESSED_DIR / ident)


if __name__ == "__main__":
    main()
