"""Strategi v2 (gld-v2-vt): guld som innehav, 1x, long eller delvis i kassa. Ren funktion, inget nätverk.

Vikt = min(1, 15 % / realiserad årsvolatilitet senaste 60 dagarna). Lugnt guld = fullt innehav,
stormigt guld = mindre innehav. Vald i förväg (lärobokens standardvärden) och testad på GLD 2004-2026
i research/v2.py: ungefär samma avkastning som köp och behåll, lägre svängningar, mindre ras.
Ingen hävstång och ingen blankning: riktig GLD, ingen nattavgift.
"""
import math

VERSION = "gld-v2-vt"
TARGET_VOL, VOL_N, REBALANCE_BAND = 0.15, 60, 0.10


def target_weight(daily_closes: list[float]) -> float | None:
    """Målvikt 0..1 av kapitalet i GLD, från färdiga dagsstängningar (äldst först). None vid för lite data."""
    if len(daily_closes) < VOL_N + 1:
        return None
    w = daily_closes[-(VOL_N + 1):]
    rets = [b / a - 1 for a, b in zip(w, w[1:])]
    m = sum(rets) / VOL_N
    vol = math.sqrt(sum((x - m) ** 2 for x in rets) / (VOL_N - 1) * 252)
    return 1.0 if vol <= 0 else min(1.0, TARGET_VOL / vol)


def needs_rebalance(current: float, target: float) -> bool:
    """Handla bara när skillnaden är stor nog att vara värd avgiften (eller vid väg till/från noll)."""
    return abs(target - current) > REBALANCE_BAND or (target == 0) != (current == 0)
