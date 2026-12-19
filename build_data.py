#!/usr/bin/env python3
"""
Fusionne les 5 fichiers JSON en un seul fichier `data.js` lu par index.html.

Fichiers requis dans le même dossier :
  league_info.json, team_rosters.json, draft_picks.json,
  fantrax_players.json, nhl_contracts.json
"""
import json
import os
import re
import shutil
import sys
import time
import unicodedata
from collections import defaultdict


try:
    import requests
except ImportError:  # le plafond retombera sur les valeurs de secours
    requests = None

TEAMS_API = "https://nhl.hockey-statistics.com/api/v1/contracts/teams"

# Valeurs de secours (plafond supérieur de la LNH), utilisées si l'API ne répond pas
CAP_TABLE = {
    2026: (104_000_000, "officiel"),
    2027: (113_500_000, "annoncé"),
    2028: (127_500_000, "estimé"),   # estimation LNH, sept. 2026
}


def parse_cap(payload):
    """Extrait le plafond (capCeilingUsd) de la réponse de /contracts/teams."""
    rows = payload.get("data") if isinstance(payload, dict) else payload
    vals = [r.get("capCeilingUsd") for r in (rows or [])
            if isinstance(r, dict) and r.get("capCeilingUsd")]
    return max(set(vals), key=vals.count) if vals else None


def get_caps(start, league_cap, n=5):
    """Plafond de chaque saison : Fantrax (saison en cours), API LNH, sinon table, sinon dernier connu."""
    caps, last = [], None
    for i in range(n):
        y = start + i
        val = label = None
        if i == 0:
            val, label = league_cap, "officiel"
        else:
            if requests:
                try:
                    r = requests.get(TEAMS_API, params={"season": f"{y}-{str(y + 1)[2:]}"},
                                     headers={"User-Agent": "DynastyCapTracker/1.0"}, timeout=60)
                    r.raise_for_status()
                    val = parse_cap(r.json())
                    label = "API LNH" if val else None
                    time.sleep(1.5)
                except Exception as e:
                    print(f"  (API plafond {y}-{str(y + 1)[2:]} indisponible : {e})")
            if not val and y in CAP_TABLE:
                val, label = CAP_TABLE[y]
            if not val:
                val, label = last, "non annoncé"
        caps.append({"year": y, "cap": val, "label": label})
        last = val
    return caps


def load(f):
    with open(f, encoding="utf-8") as fh:
        return json.load(fh)


def fix(s):
    """Répare les accents abîmés (ex. 'DubÃ©' -> 'Dubé')."""
    if not isinstance(s, str):
        return s
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def norm(s):
    s = unicodedata.normalize("NFKD", fix(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(jr|sr|ii|iii)\b\.?", "", s)
    return re.sub(r"[^a-z]", "", s)


def first_last(n):
    n = fix(n)
    if "," in n:
        last, first = n.split(",", 1)
        return f"{first.strip()} {last.strip()}"
    return n


li = load("league_info.json")
tr = load("team_rosters.json")
dp = load("draft_picks.json")
fp = load("fantrax_players.json")
nc = load("nhl_contracts.json")

by_name = defaultdict(list)
for c in nc:
    by_name[norm(c["playerName"])].append(c)


POS_MAP = {"C": "F", "L": "F", "R": "F", "LW": "F", "RW": "F"}


def find_contract(fx):
    cands = by_name.get(norm(first_last(fx["name"])), [])
    if len(cands) > 1:
        same = [c for c in cands if c.get("team") == fx.get("team")]
        cands = same or cands
    if len(cands) > 1:
        fpos = fx.get("position", "")
        same = [c for c in cands if POS_MAP.get(c.get("position"), c.get("position")) == POS_MAP.get(fpos, fpos)]
        cands = same or cands
    return cands[0] if len(cands) == 1 else None


import os
overrides = {}
if os.path.exists("overrides.json"):
    raw = load("overrides.json")
    overrides = {norm(k): v for k, v in raw.items() if not k.startswith("_")}

import csv

CSV_FILE = "contrats.csv"
CSV_COLS = ["equipe", "priorite", "joueur", "pos", "equipe_lnh", "statut", "salaire",
            "fin_source", "exp_source",
            "fin_corrigee", "exp_corrigee", "salaire_futur",
            "actuel_montant", "actuel_fin", "actuel_statut", "avenir_montant", "avenir_fin", "avenir_statut",
            "note", "id"]
NEW_COLS = ["actuel_montant", "actuel_fin", "actuel_statut", "avenir_montant", "avenir_fin", "avenir_statut"]
SITE_FILE = "corrections_site.csv"   # généré par le site (mode édition)


def to_int(v):
    digits = re.sub(r"[^0-9]", "", str(v or ""))
    return int(digits) if digits else None


edits = {}
if os.path.exists(CSV_FILE):
    with open(CSV_FILE, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("id"):
                edits[row["id"]] = row

import glob

site_files = [f for f in sorted(glob.glob("corrections_site*.csv")) if "integrees" not in f]
site_edits = {}
for sf in site_files:  # plusieurs fichiers possibles (un par gérant) : le plus récent gagne
    with open(sf, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("id"):
                site_edits[row["id"]] = row

team_names = {tid: fix(t["name"]) for tid, t in li["teamInfo"].items()}
def status_of(v):
    v = str(v or "").strip().upper()[:3]
    return v if v in ("UFA", "RFA") else None


def apply_new(contract, ne, who):
    """Contrat actuel (montant / fin / statut) et contrat à venir (montant / fin / statut)."""
    a_fin, n_fin = to_int(ne["actuel_fin"]), to_int(ne["avenir_fin"])
    a_m, n_m = to_int(ne["actuel_montant"]), to_int(ne["avenir_montant"])
    good_year = lambda y: bool(y) and li["seasonYear"] + 1 <= y <= 2045
    good_amt = lambda m: bool(m) and 500_000 <= m <= 30_000_000
    c = dict(contract) if contract else None
    if a_fin:
        if good_year(a_fin):
            c = c or {"term": None, "exp": None, "type": "manuel"}
            c["end"] = a_fin
        else:
            warnings.append(f"{who} : actuel_fin '{ne['actuel_fin']}' ignorée (écris une année comme 2028)")
    if c:
        if status_of(ne["actuel_statut"]):
            c["exp"] = status_of(ne["actuel_statut"])
        if good_amt(a_m):
            c["amt"] = a_m
        if n_fin or n_m or ne["avenir_statut"]:
            if good_year(n_fin) and n_fin > c["end"]:
                c["nxt"] = {"end": n_fin, "exp": status_of(ne["avenir_statut"]), "amt": n_m if good_amt(n_m) else None}
            else:
                warnings.append(f"{who} : contrat à venir ignoré (avenir_fin doit être une année après l'expiration du contrat actuel)")
    elif any(str(v).strip() for v in ne.values()):
        warnings.append(f"{who} : aucun contrat actuel connu, donne d'abord actuel_fin")
    return c


teams, unknown = [], 0
warnings, applied = [], 0
ABSORB = "--reprendre" in sys.argv   # reprend une seule fois les valeurs saisies dans les colonnes de gauche
absorbed, n_absorbed = {}, 0
new_vals = {}

for tid, t in tr["rosters"].items():
    players = []
    for p in t["rosterItems"]:
        fx = fp.get(p["id"], {})
        c = find_contract(fx) if fx else None
        contract = None
        if c and c.get("expiryYear"):
            contract = {
                "term": c.get("termYears"),
                "end": c["expiryYear"],       # 2027 = dernière saison 2026-27
                "exp": c.get("expiryStatus"),  # UFA / RFA à l'expiration
                "type": c.get("contractStatus"),
            }
        src_contract = dict(contract) if contract else None
        ov = overrides.get(norm(first_last(fx["name"]))) if fx else None
        if ov:  # correction manuelle prioritaire
            contract = {"term": None, "end": ov["end"], "exp": ov.get("exp"),
                        "type": "manuel", "fs": ov.get("future_salary")}
        ed = edits.get(p["id"])
        if ed:  # corrections du fichier contrats.csv : elles gagnent sur tout le reste
            end, exp, fut = to_int(ed.get("fin_corrigee")), (ed.get("exp_corrigee") or "").strip().upper(), to_int(ed.get("salaire_futur"))
            if ABSORB:
                t_end = to_int(ed.get("fin_source"))
                t_exp = (ed.get("exp_source") or "").strip().upper()[:3]
                s_end = (src_contract or {}).get("end")
                s_exp = (src_contract or {}).get("exp") or ""
                got = {}
                if t_end and t_end != s_end:
                    got["end"] = t_end
                if t_exp in ("UFA", "RFA") and t_exp != s_exp:
                    got["exp"] = t_exp
                if got:
                    absorbed[p["id"]] = got
                    n_absorbed += 1
                    end = end or got.get("end")
                    exp = exp or got.get("exp", "")
            who = first_last(fx["name"]) if fx else p["id"]
            if exp:
                exp = exp[:3]
                if exp not in ("UFA", "RFA"):
                    warnings.append(f"{who} : exp_corrigee '{ed.get('exp_corrigee')}' ignoré (UFA ou RFA seulement)")
                    exp = ""
            if end and not (li["seasonYear"] + 1 <= end <= 2045):
                warnings.append(f"{who} : fin_corrigee '{ed.get('fin_corrigee')}' ignorée (écris une année comme 2031)")
                end = None
            if fut and not (500_000 <= fut <= 30_000_000):
                warnings.append(f"{who} : salaire_futur '{ed.get('salaire_futur')}' ignoré (écris un montant comme 5550000)")
                fut = None
            if end or exp or fut:
                applied += 1
            if not end and not contract and (exp or fut or (ed.get("fin_corrigee") or "").strip()):
                warnings.append(f"{who} : aucune année de fin valide dans fin_corrigee, donc AUCUN contrat créé (exp/salaire seuls ne suffisent pas)")
            if end:
                contract = {"term": None, "end": end, "exp": exp or (contract or {}).get("exp"),
                            "type": "manuel", "fs": fut or (contract or {}).get("fs")}
            elif contract and (exp or fut):
                contract = dict(contract, exp=exp or contract.get("exp"), fs=fut or contract.get("fs"))
        se = site_edits.get(p["id"], {})
        ne = {k: (se.get(k) or (ed or {}).get(k) or "") for k in NEW_COLS}
        if any(str(v).strip() for v in ne.values()):
            contract = apply_new(contract, ne, first_last(fx["name"]) if fx else p["id"])
            applied += 1
        new_vals[p["id"]] = ne
        if contract is None:
            unknown += 1
        players.append({
            "id": p["id"],
            "name": first_last(fx["name"]) if fx else p["id"],
            "pos": p["position"],
            "nhl": fx.get("team", "?"),
            "salary": p["salary"],
            "status": p["status"],
            "c": contract,
        })
        players[-1]["_src"] = src_contract
        players[-1]["_ov"] = ov
    teams.append({"id": tid, "name": team_names.get(tid, t.get("teamName", tid)),
                  "cap": t["salaryCap"], "players": players})

teams.sort(key=lambda x: x["name"].lower())

picks = defaultdict(list)
for k in dp["futureDraftPicks"]:
    picks[k["currentOwnerTeamId"]].append({
        "year": k["year"], "round": k["round"],
        "from": team_names.get(k["originalOwnerTeamId"], "?"),
        "own": k["originalOwnerTeamId"] == k["currentOwnerTeamId"],
    })
for v in picks.values():
    v.sort(key=lambda x: (x["year"], x["round"], not x["own"]))

data = {
    "league": {
        "name": fix(li["leagueName"]),
        "seasonYear": li["seasonYear"],
        "cap": teams[0]["cap"],
        "caps": get_caps(li["seasonYear"], teams[0]["cap"]),
        "maxActive": li["rosterInfo"]["maxTotalActivePlayers"],
        "maxTotal": li["rosterInfo"]["maxTotalPlayers"],
        "maxReserve": li["rosterInfo"]["maxTotalReservePlayers"],
    },
    "teams": teams,
    "picks": picks,
    "unknownContracts": unknown,
}

# ---- Pénalités de drop : 80 % du salaire d'un joueur de plus de 3 M$, saison en cours seulement
import datetime

DROP_THRESHOLD, DROP_RATE = 3_000_000, 0.8
SNAP_FILE, PEN_FILE = "snapshot.json", "penalites.csv"
PEN_COLS = ["saison", "date", "equipe", "joueur", "salaire", "penalite", "note"]


def drop_penalty(salary):
    return round(salary * DROP_RATE) if salary > DROP_THRESHOLD else 0


today = datetime.date.today().isoformat()
season_now = li["seasonYear"]
snap_now = {p["id"]: {"team": t["name"], "name": p["name"], "salary": p["salary"]}
            for t in teams for p in t["players"]}
pen_rows, new_drops = [], []
if os.path.exists(PEN_FILE):
    with open(PEN_FILE, encoding="utf-8-sig", newline="") as fh:
        pen_rows = [r for r in csv.DictReader(fh) if (r.get("joueur") or "").strip()]
if os.path.exists(SNAP_FILE):
    prev = load(SNAP_FILE).get("players", {})
    gone = [(pid, v) for pid, v in prev.items() if pid not in snap_now]
    if len(gone) > 20:
        warnings.append(f"{len(gone)} joueurs ont disparu des rosters d'un coup : détection des drops ignorée (données incomplètes ?)")
    else:
        for pid, v in gone:  # absent de toutes les équipes = drop (un échange reste dans une équipe)
            if v["salary"] > DROP_THRESHOLD:
                row = {"saison": season_now, "date": today, "equipe": v["team"], "joueur": v["name"],
                       "salaire": int(v["salary"]), "penalite": drop_penalty(v["salary"]),
                       "note": "détecté automatiquement"}
                pen_rows.append(row)
                new_drops.append(row)
with open(SNAP_FILE, "w", encoding="utf-8") as fh:
    json.dump({"date": today, "players": snap_now}, fh, ensure_ascii=False)
with open(PEN_FILE, "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=PEN_COLS)
    w.writeheader()
    for r in pen_rows:
        w.writerow({c: r.get(c, "") for c in PEN_COLS})

team_by_name = {t["name"].strip().lower(): t["id"] for t in teams}
penalties = defaultdict(list)
for r in pen_rows:
    if to_int(r.get("saison")) != season_now:
        continue  # une pénalité ne vaut que pour la saison en cours
    tid = team_by_name.get((r.get("equipe") or "").strip().lower())
    sal = to_int(r.get("salaire")) or 0
    pen_txt = str(r.get("penalite", "")).strip()
    pen = to_int(pen_txt) if pen_txt != "" else drop_penalty(sal)
    if not tid:
        warnings.append(f"penalites.csv : équipe '{r.get('equipe')}' introuvable pour {r.get('joueur')} (écris le nom exact de l'équipe)")
        continue
    if pen:
        penalties[tid].append({"name": r["joueur"], "salary": sal, "pen": pen, "date": r.get("date") or ""})
data["penalties"] = penalties
data["dropRule"] = {"threshold": DROP_THRESHOLD, "rate": DROP_RATE}


def prio(p):
    if p["status"] != "MINORS":
        return "1-À compléter" if p["_src"] is None else "2-À vérifier"
    return "3-Mineures"


csv_existed = bool(edits)
current_ids = set()
rows = []
for t in teams:
    for p in t["players"]:
        current_ids.add(p["id"])
        old = edits.get(p["id"])
        ov = p["_ov"] or {}
        s = p["_src"] or {}
        o = old or {}
        note = o.get("note") or ""
        ab = absorbed.get(p["id"], {})
        if ab.get("end") and to_int(o.get("fin_corrigee")) and ab["end"] != to_int(o.get("fin_corrigee")):
            note = (note + f" [contrat en cours saisi : fin {ab['end']}]").strip()
        # joueur arrivé (ou revenu) dans la ligue depuis la dernière génération
        if csv_existed and (old is None or str(o.get("priorite", "")).startswith("9")):
            note = "NOUVEAU" if note.strip().lower() in ("", "ok") else "NOUVEAU | " + note
        if str(site_edits.get(p["id"], {}).get("verifie", "")).strip().lower() in ("oui", "ok", "1", "x", "true"):
            if not note.strip() or note.strip().lower().startswith("nouveau"):
                note = "ok"
        if note.strip().lower().startswith("nouveau"):
            p["new"] = True
        rows.append({
            "equipe": t["name"], "priorite": prio(p), "joueur": p["name"], "pos": p["pos"],
            "equipe_lnh": p["nhl"], "statut": p["status"], "salaire": int(p["salary"]),
            "fin_source": s.get("end") or "", "exp_source": s.get("exp") or "",
            "fin_corrigee": o.get("fin_corrigee") or ov.get("end") or ab.get("end") or "",
            "exp_corrigee": o.get("exp_corrigee") or ov.get("exp") or ab.get("exp") or "",
            "salaire_futur": o.get("salaire_futur") or ov.get("future_salary") or "",
            **{k: new_vals.get(p["id"], {}).get(k, "") for k in NEW_COLS},
            "note": note, "id": p["id"],
        })
# joueurs partis de la ligue : on garde leurs corrections au cas où ils reviendraient
for pid, o in edits.items():
    if pid not in current_ids:
        row = {c: o.get(c, "") for c in CSV_COLS}
        row.update({"equipe": "(hors ligue)", "priorite": "9-Hors ligue", "statut": ""})
        rows.append(row)


def sal_key(r):
    return -(to_int(r.get("salaire")) or 0)


rows.sort(key=lambda r: (r["equipe"].lower(), r["priorite"], sal_key(r)))
if os.path.exists(CSV_FILE):
    shutil.copy(CSV_FILE, "contrats_precedent.csv")  # filet de sécurité
with open(CSV_FILE, "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=CSV_COLS)
    w.writeheader()
    w.writerows(rows)

data["newPlayers"] = [{"name": p["name"], "team": t["name"]}
                      for t in teams for p in t["players"] if p.get("new")]

if site_files:
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    for i, sf in enumerate(site_files, 1):
        os.replace(sf, f"corrections_site_integrees_{stamp}_{i}.csv")
    print(f"Corrections du site intégrées : {len(site_edits)} joueur(s) venant de {len(site_files)} fichier(s) (archivés)")

for t in teams:  # nettoyage des champs internes avant l'écriture de data.js
    for p in t["players"]:
        p.pop("_src", None)
        p.pop("_ov", None)

with open("data.js", "w", encoding="utf-8") as f:
    f.write("window.DATA = " + json.dumps(data, ensure_ascii=False) + ";\n")

total = sum(len(t["players"]) for t in teams)
if ABSORB:
    print(f"Valeurs reprises des colonnes de gauche (fin_source / exp_source) : {n_absorbed}")
print(f"Corrections du fichier contrats.csv appliquées : {applied}")
if warnings:
    print("ATTENTION, valeurs ignorées :")
    for w_ in warnings:
        print("  -", w_)
print("Plafonds :", [(c["year"], c["cap"], c["label"]) for c in data["league"]["caps"]])
missing = [(t["name"], p["name"], p["status"]) for t in teams for p in t["players"]
           if p["c"] is None and p["status"] != "MINORS"]
print(f"Hors club-école encore sans contrat : {len(missing)}")
for m in missing[:40]:
    print("  -", m[1], f"({m[0]}, {m[2]})")
if data["newPlayers"]:
    print(f"JOUEURS NOUVEAUX À RÉVISER : {len(data['newPlayers'])}")
    for x in data["newPlayers"]:
        print("  -", x["name"], f"({x['team']})")
if new_drops:
    print(f"DROPS DÉTECTÉS : {len(new_drops)} (ajoutés à penalites.csv)")
    for r in new_drops:
        print(f"  - {r['joueur']} ({r['equipe']}) : salaire {r['salaire']:,} $, pénalité {r['penalite']:,} $")
print(f"OK : {len(teams)} équipes, {total} joueurs, {total - unknown} contrats LNH liés, "
      f"{unknown} sans contrat connu. -> data.js, contrats.csv")
