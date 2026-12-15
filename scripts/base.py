"""Utilidades comuns: rede, estatística, formatação e registro de status das fontes."""
from __future__ import annotations

import datetime as dt
import json
import statistics as st
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
AUDIO = ROOT / "audio"
CACHE = DATA / "cache"
CACHE.mkdir(parents=True, exist_ok=True)
TZ = dt.timezone(dt.timedelta(hours=-3))
NOW = dt.datetime.now(TZ)
TODAY = NOW.date()
UA = {"User-Agent": "dados-esportes/1.0 (+github.com/adrianobarrosc/dados-esportes)"}
STATUS: dict[str, dict] = {}


def log(*a):
    print("[dados-esportes]", *a, file=sys.stderr, flush=True)


class LimiteDeRequisicoes(Exception):
    """A fonte recusou por excesso de chamadas (HTTP 429): quem chamou deve parar e tentar na próxima coleta."""


def get_json(url, headers=None, timeout=30, retries=2, data=None):
    h = dict(UA)
    h.update(headers or {})
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=h, data=data)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            if getattr(e, "code", None) == 429:
                raise LimiteDeRequisicoes(url) from e
            last = e
            time.sleep(1.5 * (i + 1))
    raise last


def mark(fonte, ok, msg, n=0):
    STATUS[fonte] = {"ok": ok, "mensagem": msg, "registros": n}
    log(fonte, "OK" if ok else "—", msg)


def num(x, d=0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def br(x, casas=2):
    if isinstance(x, int) or (isinstance(x, float) and x.is_integer() and casas == 0):
        return str(int(x))
    return f"{x:.{casas}f}".replace(".", ",")


def linreg(xs, ys):
    n = len(xs)
    if n < 3:
        return 0.0, (sum(ys) / n if n else 0.0)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0, my
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return b, my - b * mx


def pearson(xs, ys):
    if len(xs) < 3:
        return None
    try:
        return st.correlation(xs, ys)
    except Exception:  # noqa: BLE001
        return None


def pythag(pf, pa, k):
    if pf <= 0 and pa <= 0:
        return 0.5
    return pf ** k / (pf ** k + pa ** k)
