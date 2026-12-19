#!/usr/bin/env python3
"""
Étape 2 : récupère
  1) la liste des joueurs Fantrax (noms, équipes LNH)  -> fantrax_players.json
  2) les contrats LNH de la source gratuite Hockey-Statistics -> nhl_contracts.json

Usage (même terminal que d'habitude) :
    python fetch_names_and_contracts.py
"""

import json
import os
import sys
import time

import requests

HEADERS = {"User-Agent": "DynastyCapTracker/1.0"}
API_KEY = os.environ.get("FANTRAX_API_KEY", "")

# ---- 1) Fantrax : liste des joueurs (noms) --------------------------------
FANTRAX_PLAYERS_URL = "https://www.fantrax.com/fxea/general/getPlayerIds"

# ---- 2) Contrats LNH (API publique, gratuite, sans clé) -------------------
CONTRACTS_URL = "https://nhl.hockey-statistics.com/api/v1/contracts/players"
SEASON = "2026-27"
PAGE = 200  # maximum permis par l'API


def save(data, filename):
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"  -> sauvegardé : {filename}")


def fetch_fantrax_players():
    print("\n1) Liste des joueurs Fantrax ...")
    params = {"sport": "NHL"}
    if API_KEY:
        params["apiKey"] = API_KEY
    r = requests.get(FANTRAX_PLAYERS_URL, params=params, headers=HEADERS,
                     timeout=60, allow_redirects=True)
    print("  statut HTTP :", r.status_code)
    r.raise_for_status()
    data = r.json()
    save(data, "fantrax_players.json")

    # Aperçu pour valider le format
    sample = None
    if isinstance(data, dict):
        first_key = next(iter(data))
        sample = {first_key: data[first_key]}
    elif isinstance(data, list) and data:
        sample = data[0]
    print("  Exemple d'entrée :")
    print(json.dumps(sample, ensure_ascii=False, indent=2)[:600])


def fetch_contracts():
    print(f"\n2) Contrats LNH, saison {SEASON} ...")
    rows, offset = [], 0
    while True:
        r = requests.get(
            CONTRACTS_URL,
            params={"season": SEASON, "limit": PAGE, "offset": offset},
            headers=HEADERS, timeout=60,
        )
        if r.status_code == 429:
            wait = int(r.headers.get("Retry-After", "30"))
            print(f"  limite atteinte, pause de {wait} s ...")
            time.sleep(wait)
            continue
        r.raise_for_status()
        payload = r.json()
        batch = payload.get("data", payload) if isinstance(payload, dict) else payload
        if not batch:
            break
        rows.extend(batch)
        print(f"  {len(rows)} contrats récupérés ...")
        if len(batch) < PAGE:
            break
        offset += PAGE
        time.sleep(1.5)  # on reste bien sous 60 requêtes/minute

    save(rows, "nhl_contracts.json")
    if rows:
        print("  Exemple de contrat :")
        print(json.dumps(rows[0], ensure_ascii=False, indent=2)[:800])


def main():
    failed = []
    for step in (fetch_fantrax_players, fetch_contracts):
        try:
            step()
        except Exception as e:  # on continue, mais on signale l'échec
            print(f"  ERREUR : {e}")
            failed.append(step.__name__)
    if failed:
        print(f"\nÉCHEC : {', '.join(failed)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
