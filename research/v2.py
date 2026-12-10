"""Forskning v2: guld som långsiktigt innehav, 1x (riktig GLD, ingen hävstång, ingen nattavgift), long eller kassa.

Kör: python -m research.v2 <gld_yahoo.json> [etoro_d1.json]
Data: GLD dagsdata från Yahoo (nov 2004 ->), kontroll mot eToros egna dagsstaplar (2018 ->).

Kandidater bestämda i förväg med lärobokens standardvärden (ingen parameteroptimering):
  bh         köp och behåll
  sma200     long över 200-dagars snitt, annars kassa
  sma200b    samma med ±2 % buffert
  tsmom      12-månadersmomentum (stängning > stängning för 252 dagar sedan)
  vt         köp och behåll, vikt = min(1, 15 % / realiserad vol 60 d)
  sma200b_vt sma200b × vt-vikten
  tsmom_vt   tsmom × vt-vikten
  blend_vt   snittet av sma200b och tsmom (0, ½, 1) × vt-vikten
Signal på dagens stängning, ombalansering på nästa dags öppning, bara om vikten ändras mer än 10 %-enheter
(eller till/från 0). Kostnad: 0,15 % avgift + 0,02 % halv spread per omsatt belopp (eToro, 1x long).
Kassa ger 0 % (försiktigt; i verkligheten ger kassa ibland ränta, vilket gynnar strategierna som går ur).
"""
import json
import math
import sys
from datetime import datetime, timezone

COST, BAND, TARGET_VOL, VOL_N = 0.0017, 0.10, 0.15, 60
PERIODS = [("2005-2011 tjurmarknad", 2005, 2011), ("2012-2015 björnmarknad", 2012, 2015),
           ("2016-2022 blandat", 2016, 2022), ("2023-2026 tjur + ras", 2023, 2026)]


def load_yahoo(path):
    r = json.load(open(path))["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    rows = [(datetime.fromtimestamp(t, timezone.utc), o, c) for t, o, c in zip(r["timestamp"], q["open"], q["close"])
            if o and c]
    return [x[0] for x in rows], [x[1] for x in rows], [x[2] for x in rows]


def load_etoro(path):
    rows = json.load(open(path))
    return ([datetime.fromisoformat(x["time"].replace("Z", "+00:00")) for x in rows],
            [float(x["open"]) for x in rows], [float(x["close"]) for x in rows])


def signals(c):
    """Målvikt per dag (beslut på stängning), None innan historiken räcker."""
    n = len(c)
    rets = [0.0] + [c[i] / c[i - 1] - 1 for i in range(1, n)]
    out = {k: [None] * n for k in ("bh", "sma200", "sma200b", "tsmom", "vt", "sma200b_vt", "tsmom_vt", "blend_vt")}
    s200 = None
    band_pos = 0
    for i in range(n):
        if i >= 199:
            s200 = sum(c[i - 199:i + 1]) / 200
            if band_pos == 0 and c[i] > s200 * 1.02:
                band_pos = 1
            elif band_pos == 1 and c[i] < s200 * 0.98:
                band_pos = 0
        if i < 252:
            continue
        w = rets[i - VOL_N + 1:i + 1]
        m = sum(w) / VOL_N
        vol = math.sqrt(sum((x - m) ** 2 for x in w) / (VOL_N - 1) * 252)
        vt = min(1.0, TARGET_VOL / vol) if vol > 0 else 1.0
        sma = int(c[i] > s200)
        ts = int(c[i] > c[i - 252])
        out["bh"][i] = 1.0
        out["sma200"][i] = float(sma)
        out["sma200b"][i] = float(band_pos)
        out["tsmom"][i] = float(ts)
        out["vt"][i] = vt
        out["sma200b_vt"][i] = band_pos * vt
        out["tsmom_vt"][i] = ts * vt
        out["blend_vt"][i] = (band_pos + ts) / 2 * vt
    return out


def simulate(dates, o, c, target):
    """Dagliga avkastningar efter kostnad, från första dagen alla strategier har en signal."""
    start = next(i for i, t in enumerate(target) if t is not None)
    w, eq, curve, trades, turnover, wsum = 0.0, 1.0, [], 0, 0.0, 0.0
    for i in range(start + 1, len(c)):
        tgt = target[i - 1]
        r_gap = w * (o[i] / c[i - 1] - 1)               # natten med gammal vikt
        if tgt is not None and (abs(tgt - w) > BAND or (tgt == 0) != (w == 0)):
            turnover += abs(tgt - w)
            eq *= 1 - abs(tgt - w) * COST
            trades += 1
            w = tgt
        eq *= (1 + r_gap) * (1 + w * (c[i] / o[i] - 1))
        wsum += w
        curve.append((dates[i], eq))
    return curve, trades, turnover, wsum / max(1, len(curve))


def stats(curve, y0=None, y1=None):
    pts = [(d, e) for d, e in curve if (y0 is None or d.year >= y0) and (y1 is None or d.year <= y1)]
    if len(pts) < 20:
        return None
    base = pts[0][1]
    eqs = [e / base for _, e in pts]
    rets = [b / a - 1 for a, b in zip(eqs, eqs[1:])]
    yrs = (pts[-1][0] - pts[0][0]).days / 365.25
    cagr = eqs[-1] ** (1 / yrs) - 1
    m = sum(rets) / len(rets)
    sd = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1)) * math.sqrt(252)
    peak, dd = 1.0, 0.0
    for e in eqs:
        peak = max(peak, e)
        dd = min(dd, e / peak - 1)
    return {"tot": eqs[-1] - 1, "cagr": cagr, "vol": sd, "sharpe": m * 252 / sd if sd else 0, "dd": dd,
            "calmar": cagr / -dd if dd else 0}


def years(curve):
    out, prev = {}, None
    for d, e in curve:
        if prev is None:
            prev = e
        out.setdefault(d.year, [prev, e])[1] = e
        if d.year not in out or out[d.year][0] is None:
            pass
    first, res = None, {}
    for y in sorted(out):
        a, b = out[y]
        res[y] = b / (first if first is not None else a) - 1
        first = b
    return res


def report(dates, o, c, label):
    sig = signals(c)
    res = {k: simulate(dates, o, c, v) for k, v in sig.items()}
    print(f"\n=== {label}: {dates[0]:%Y-%m-%d} -> {dates[-1]:%Y-%m-%d}, GLD {c[0]:.2f} -> {c[-1]:.2f} ===")
    print(f"{'strategi':12}{'per år':>8}{'totalt':>9}{'vol':>7}{'Sharpe':>8}{'max ras':>9}{'Calmar':>8}"
          f"{'snittvikt':>10}{'affärer/år':>11}")
    for k, (curve, trades, turn, avgw) in res.items():
        s = stats(curve)
        yrs = (curve[-1][0] - curve[0][0]).days / 365.25
        print(f"{k:12}{s['cagr']:8.1%}{s['tot']:9.0%}{s['vol']:7.1%}{s['sharpe']:8.2f}{s['dd']:9.1%}"
              f"{s['calmar']:8.2f}{avgw:10.0%}{trades / yrs:11.1f}")
    print("\nPer period (per år / max ras):")
    print(f"{'strategi':12}" + "".join(f"{p[0]:>26}" for p in PERIODS))
    for k, (curve, *_rest) in res.items():
        cells = ""
        for _, a, b in PERIODS:
            s = stats(curve, a, b)
            cells += f"{'-':>26}" if s is None else f"{s['cagr']:>13.1%} / {s['dd']:>8.1%}  "
        print(f"{k:12}{cells}")
    yr = {k: years(v[0]) for k, v in res.items()}
    print("\nPer kalenderår:")
    print(f"{'år':6}" + "".join(f"{k:>12}" for k in res))
    for y in sorted(yr["bh"]):
        print(f"{y:<6}" + "".join(f"{yr[k].get(y, 0):12.1%}" for k in res))
    return res


def main():
    d, o, c = load_yahoo(sys.argv[1])
    report(d, o, c, "Yahoo GLD")
    if len(sys.argv) > 2:
        report(*load_etoro(sys.argv[2]), "eToro GLD (kontroll)")


if __name__ == "__main__":
    main()
