"""
Lecture des matchs de la Hockey India League (HIL) sur le site officiel hockeyindialeague.com (21/12/2026, demande de Piet).

La page publique « Matches » charge tous les matchs d'une saison par une demande
POST https://hockeyindialeague.com/api/fixtures  {"season_year": "2026"}  -> JSON :
  fixtures = [{date, time (heure indienne), tournament_name, gender (1 hommes, 2 dames ; 0 en 2025-26),
               match_no, t1_name, t2_name, team1_score, team2_score, team1_penalty_score, team2_penalty_score,
               penalty (shoot-out), statusTag (VS = a venir, FT = termine), team1_tbc / team2_tbc, team1_logo, venue}]
Matchs de phase finale : team1_tbc / team2_tbc renseignes (« Rank 1 », « Winner Q1 »...). Tant que l'equipe
n'est pas connue, t1_name vaut ce texte : le match est ignore. Classement = matchs sans tbc seulement.

Deux poules : hil-m (hommes) et hil-w (dames). Points comme sur le site officiel (verifie sur le
classement 2025-26) : victoire 3, victoire aux tirs au but 2, defaite aux tirs au but 1, defaite 0.
Une meme affiche peut se jouer plusieurs fois (aller, retour, phase finale) : n° de rencontre « leg ».
"""
import datetime as dt
import json
import urllib.request
from zoneinfo import ZoneInfo

URL = "https://hockeyindialeague.com/api/fixtures"
IST = ZoneInfo("Asia/Kolkata")
BXL = ZoneInfo("Europe/Brussels")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15 PronosHockeyFamille/1.0"
POOL_NAME = {"M": "Hockey India League Men - {season}", "W": "Hockey India League Women - {season}"}
PLACEHOLDER_LOGO = "hil_logo"


def fetch(season_year, timeout=45):
    body = json.dumps({"season_year": str(season_year)}).encode("utf-8")
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "User-Agent": UA, "Content-Type": "application/json", "Accept": "application/json",
        "Referer": "https://hockeyindialeague.com/matches"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode("utf-8"))
    if not d.get("success", True) or not isinstance(d.get("fixtures"), list):
        raise ValueError("reponse inattendue de hockeyindialeague.com")
    return d["fixtures"]


def bxl(date, time):
    """date + heure indienne -> (date, heure) a Bruxelles"""
    try:
        t = dt.datetime.fromisoformat(f"{date}T{(time or '00:00')[:5]}").replace(tzinfo=IST).astimezone(BXL)
        return t.date().isoformat(), (t.strftime("%H:%M") if time else None)
    except (TypeError, ValueError):
        return date, (time or "")[:5] or None


def gender_of(f):
    if f.get("gender") in (1, 2):
        return "M" if f["gender"] == 1 else "W"
    return "W" if "women" in (f.get("tournament_name") or "").lower() else "M"


def num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def parse(fixtures, season_from, season_to):
    """-> {g: [match dicts]} avec g = 'M' ou 'W' ; logos {equipe: url}"""
    out, logos = {}, {}
    for f in fixtures:
        if not (season_from <= (f.get("date") or "") <= season_to):
            continue
        t1, t2 = (f.get("t1_name") or "").strip(), (f.get("t2_name") or "").strip()
        if not t1 or not t2 or t1 == (f.get("team1_tbc") or "").strip() or t2 == (f.get("team2_tbc") or "").strip():
            continue  # phase finale dont les equipes ne sont pas encore connues
        g = gender_of(f)
        suf = " (D)" if g == "W" else " (H)"
        a, b = t1 + suf, t2 + suf
        for t, lg in ((a, f.get("team1_logo")), (b, f.get("team2_logo"))):
            if lg and PLACEHOLDER_LOGO not in lg:
                logos[t] = lg
        date, time = bxl(f.get("date"), f.get("time"))
        tag = (f.get("statusTag") or "").upper()
        sa, sb = num(f.get("team1_score")), num(f.get("team2_score"))
        done = tag == "FT" or (sa is not None and sb is not None and tag not in ("VS", "LIVE", ""))
        if not done:
            sa = sb = None
        soa = sob = so = None
        if done and f.get("penalty"):
            soa, sob = num(f.get("team1_penalty_score")), num(f.get("team2_penalty_score"))
            if sa == sb and soa is not None and sob is not None and soa != sob:
                so = "A" if soa > sob else "B"
        status = "En cours" if tag == "LIVE" else None
        out.setdefault(g, []).append({
            "id": f.get("id"), "g": g, "date": date, "time": time, "a": a, "b": b,
            "sa": sa, "sb": sb, "so": so, "soa": soa, "sob": sob, "status": status,
            "venue": (f.get("venue") or "").strip() or None,
            "group": not (f.get("team1_tbc") or f.get("team2_tbc")),
            "ist": (f.get("date") or "") + (f.get("time") or ""),
        })
    for ms in out.values():
        ms.sort(key=lambda x: (x["ist"], str(x["id"])))
        seen = {}
        for x in ms:   # 1re, 2e... rencontre d'une meme affiche, dans l'ordre du calendrier
            k = frozenset((x["a"], x["b"]))
            seen[k] = seen.get(k, 0) + 1
            x["leg"] = seen[k]
        ms.sort(key=lambda x: (x["date"] or "9999", x["time"] or "", x["ist"]))
    return out, logos


def standings(ms):
    """[rang, equipe, J, G, P, N, BP, BC, Pts] sur les matchs de groupe ; N = nuls avant tirs au but"""
    teams = []
    for m in ms:
        if m["group"]:
            for t in (m["a"], m["b"]):
                if t not in teams:
                    teams.append(t)
    s = {t: {"j": 0, "g": 0, "p": 0, "n": 0, "bp": 0, "bc": 0, "pts": 0} for t in teams}
    for m in ms:
        if not m["group"] or m["sa"] is None:
            continue
        a, b = s[m["a"]], s[m["b"]]
        a["j"] += 1; b["j"] += 1
        a["bp"] += m["sa"]; a["bc"] += m["sb"]; b["bp"] += m["sb"]; b["bc"] += m["sa"]
        if m["sa"] > m["sb"]:
            a["g"] += 1; b["p"] += 1; a["pts"] += 3
        elif m["sa"] < m["sb"]:
            b["g"] += 1; a["p"] += 1; b["pts"] += 3
        else:
            a["n"] += 1; b["n"] += 1
            if m["so"] == "A":
                a["pts"] += 2; b["pts"] += 1
            elif m["so"] == "B":
                b["pts"] += 2; a["pts"] += 1
            else:
                a["pts"] += 1; b["pts"] += 1
    rows = sorted(teams, key=lambda t: (-s[t]["pts"], -(s[t]["bp"] - s[t]["bc"]), -s[t]["bp"], t))
    return [[i + 1, t, s[t]["j"], s[t]["g"], s[t]["p"], s[t]["n"], s[t]["bp"], s[t]["bc"], s[t]["pts"]] for i, t in enumerate(rows)]


def season_label(season_from):
    y = int(season_from[:4])
    return f"{y}-{str(y + 1)[2:]}"


def collect(get, season_from, season_to, log=print, fixtures=None):
    """-> ([(pool_id, nom, [matchs], classement)], {equipe: url du logo}) ; `get` n'est pas utilise (demande POST)"""
    if fixtures is None:
        fixtures = fetch(season_from[:4])
    by_g, logos = parse(fixtures, season_from, season_to)
    res, label = [], season_label(season_from)
    for g in ("M", "W"):
        ms = by_g.get(g) or []
        log(f"Hockey India League {'hommes' if g == 'M' else 'dames'} : {len(ms)} match(s), {sum(1 for m in ms if m['sa'] is not None)} joue(s)")
        if ms:
            res.append(("hil-" + g.lower(), POOL_NAME[g].format(season=label), ms, standings(ms)))
    return res, logos
