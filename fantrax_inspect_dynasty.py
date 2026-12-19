#!/usr/bin/env python3
"""
Inspection de l'API Fantrax v1.8 (Beta) pour DynastyCapTracker.

Appelle getLeagueInfo, getTeamRosters et getDraftPicks, sauvegarde les
réponses brutes en JSON et affiche le résumé d'une équipe.

Usage :
    pip install requests
    export FANTRAX_API_KEY="ta_cle_single_league"
    python fantrax_inspect_dynasty.py
"""

import json
import os
import sys

import requests

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
API_KEY = os.environ.get("FANTRAX_API_KEY", "COLLE_TA_CLE_ICI")

# ATTENTION : le nom du paramètre / header d'authentification n'est pas
# garanti ici. Vérifie la doc Fantrax v1.8 et ajuste ces constantes si
# nécessaire. Par défaut, la clé est envoyée en paramètre de requête.
AUTH_PARAM_NAME = "apiKey"      # mets None pour ne pas l'envoyer en query
AUTH_HEADER_NAME = None         # ex. "Authorization" si la doc l'exige
AUTH_HEADER_VALUE = None        # ex. f"Bearer {API_KEY}"

BASE_URL = "https://www.fantrax.com/fxea/general"
ENDPOINTS = {
    "league_info": f"{BASE_URL}/getLeagueInfo",
    "team_rosters": f"{BASE_URL}/getTeamRosters",
    "draft_picks": f"{BASE_URL}/getDraftPicks",
}

HEADERS = {"User-Agent": "DynastyCapTracker/1.0"}
if AUTH_HEADER_NAME and AUTH_HEADER_VALUE:
    HEADERS[AUTH_HEADER_NAME] = AUTH_HEADER_VALUE

TIMEOUT = 30


# --------------------------------------------------------------------------
# Appels API
# --------------------------------------------------------------------------
def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    session.max_redirects = 5  # suit les 307 (clé single-league -> leagueId)
    return session


def fetch(session: requests.Session, name: str, url: str):
    params = {AUTH_PARAM_NAME: API_KEY} if AUTH_PARAM_NAME else {}
    resp = session.get(url, params=params, timeout=TIMEOUT, allow_redirects=True)

    if resp.history:
        chaine = " -> ".join(str(r.status_code) for r in resp.history)
        print(f"[{name}] redirections suivies : {chaine} -> {resp.status_code}")

    resp.raise_for_status()
    return resp.json()


def save_json(data, filename: str) -> None:
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"  -> sauvegardé : {filename}")


# --------------------------------------------------------------------------
# Résumé console (tolérant : la structure exacte est inconnue)
# --------------------------------------------------------------------------
def find_rosters(data):
    """Retourne un dict {teamId: {...}} quelle que soit l'enveloppe."""
    if isinstance(data, dict):
        if isinstance(data.get("rosters"), dict):
            return data["rosters"]
        return data
    return {}


def print_team_summary(rosters: dict) -> None:
    if not rosters:
        print("\nAucune équipe trouvée dans team_rosters.json "
              "- ouvre le fichier pour inspecter la structure.")
        return

    team_id = next(iter(rosters))
    team = rosters[team_id]
    print("\n" + "=" * 70)
    print(f"RÉSUMÉ D'UNE ÉQUIPE  (id : {team_id})")
    print("=" * 70)

    if isinstance(team, dict):
        print("Clés de l'équipe :", list(team.keys()))
        print("Nom :", team.get("teamName") or team.get("name") or "?")
        players = team.get("rosterItems") or team.get("players") or []
    else:
        players = team

    print(f"Nombre d'entrées de roster : {len(players)}")

    statuts = {}
    for p in players:
        s = p.get("status") if isinstance(p, dict) else None
        statuts[s] = statuts.get(s, 0) + 1
    print("Répartition par statut :", statuts)
    print("(attendu : ACTIVE, RESERVE, MINORS, INJURED_RESERVE)")

    if players:
        print("\nChamps bruts du premier joueur :")
        print(json.dumps(players[0], ensure_ascii=False, indent=2))
        if len(players) > 1:
            print("\nChamps bruts du dernier joueur (comparaison) :")
            print(json.dumps(players[-1], ensure_ascii=False, indent=2))


def main() -> int:
    if API_KEY == "COLLE_TA_CLE_ICI":
        print("Définis ta clé : export FANTRAX_API_KEY='...' ou modifie API_KEY.")
        return 1

    session = make_session()
    results = {}
    failed = []

    for name, url in ENDPOINTS.items():
        print(f"\nAppel de {name} ...")
        try:
            results[name] = fetch(session, name, url)
            save_json(results[name], f"{name}.json")
        except requests.HTTPError as e:
            print(f"  ERREUR HTTP sur {name} : {e}")
            print(f"  Réponse : {e.response.text[:300]}")
            failed.append(name)
        except (requests.RequestException, ValueError) as e:
            print(f"  ERREUR sur {name} : {e}")
            failed.append(name)

    if "team_rosters" in results:
        print_team_summary(find_rosters(results["team_rosters"]))

    if failed:
        print(f"\nÉCHEC : {', '.join(failed)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
