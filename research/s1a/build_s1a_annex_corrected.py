import csv
import hashlib
import json
import os
import platform
import sys
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

# ====================== À ADAPTER ======================
CSV_PATH = r"C:\xau-trading-data\XAUUSD_M5_raw.csv"
EXPECTED_CSV_SHA256 = "2f5de132d11395b829d0622be4c1ac61589f0896bf6774b9c36e317c868172f3"
TIME_COL = "time_epoch"
SYMBOL = "XAUUSD"                      # le même symbole que l'export
TERMINAL_PATH = None                   # ex. r"C:\Program Files\MetaTrader 5\terminal64.exe"
OUT_DIR = r"C:\xau-trading-data\analysis\S1-A_B2_classified_20261129"
VERIFY_LIST_CSV = None                 # ex. r"C:\xau-trading-data\analysis\S1-A_verify_list.csv"
EXPECTED_INTERRUPTIONS = 408
B2_MOTIFS = [(86100, 3900), (82500, 3900)]  # Frozen from Training only
# ========================================================

STEP = 300
TICK_CHUNK = 6 * 3600                  # multiple de 300
RETRIES = 3
REPEATS = 2                            # chaque méthode de bougies est appelée REPEATS fois, indépendamment
B1_MIN_DELTA = 40 * 3600
B2_MIN, B2_MAX = 3600, 7500
B2_WIN_START, B2_WIN_END = 22 * 3600, 1 * 3600     # fenêtre à cheval sur minuit, bornes incluses
B2_TOLERANCE = 300
PARTITIONS = [                          # UTC, début inclus / fin exclue
    ("training", "2025-06-20", "2026-04-01"),
    ("validation", "2026-04-01", "2026-08-01"),
    ("out_of_sample", "2026-08-01", "2026-11-28"),
]
EXPECTED_C_EVENTS = {                   # contrôle attendu (protocole, section 7, point 4)
    "G20250703T030000Z": (4, 105),
    "G20251023T200500Z": (22, 1),
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def utc(sec):
    return datetime.fromtimestamp(int(sec), timezone.utc)


def iso(sec):
    return utc(sec).strftime("%Y-%m-%dT%H:%M:%SZ")


def gap_id_of(t0):
    return "G" + utc(t0).strftime("%Y%m%dT%H%M%SZ")


def partition_of(sec):
    for name, a, b in PARTITIONS:
        lo = int(datetime.fromisoformat(a).replace(tzinfo=timezone.utc).timestamp())
        hi = int(datetime.fromisoformat(b).replace(tzinfo=timezone.utc).timestamp())
        if lo <= sec < hi:
            return name
    return "outside"


def load_epochs():
    df = pd.read_csv(CSV_PATH, usecols=[TIME_COL])
    col = df[TIME_COL]
    if pd.api.types.is_numeric_dtype(col):
        ts = pd.to_datetime(col, unit="s", utc=True)
    else:
        ts = pd.to_datetime(col, utc=True)
    epoch = ((ts - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(seconds=1)).to_numpy(dtype="int64")
    return epoch


def covers_full_saturday(t0, t1):
    """L'interruption [t0+300, t1) contient-elle un samedi UTC entier (00:00 à 24:00) ?"""
    lo = t0 + STEP
    d = -(-lo // 86400)                  # premier jour entier >= lo
    d = d + ((2 - d) % 7)                # jour d tel que (d+3)%7 == 5, c.-à-d. samedi
    return d * 86400 >= lo and (d + 1) * 86400 <= t1


def in_b2_window(tod):
    return tod >= B2_WIN_START or tod <= B2_WIN_END


def duration_class(n):
    if n == 1:
        return "D1"
    if n <= 11:
        return "D2"
    if n <= 288:
        return "D3"
    return "D4"


def temporal_class(g):
    if g["b1"]:
        return "B1"
    if g["b2_candidate"]:
        if B2_MOTIFS is None:
            return "B2_PENDING"
        for tod, dt in B2_MOTIFS:
            if abs(g["last_candle_tod_s"] - tod) <= B2_TOLERANCE and abs(g["delta_seconds"] - dt) <= B2_TOLERANCE:
                return "B2"
        return "D"
    return "D"


def build_inventory(epoch):
    d = np.diff(epoch)
    bad = np.where((d < STEP) | (d % STEP != 0))[0]
    if len(bad):
        lines = [f"index {i}: {iso(epoch[i])} -> {iso(epoch[i+1])} (dt={int(d[i])})" for i in bad[:50]]
        raise SystemExit("ARRÊT : anomalie chronologique ou d'alignement (protocole, section 4) :\n" + "\n".join(lines))
    gaps = []
    for i in np.where(d > STEP)[0]:
        t0, t1, delta = int(epoch[i]), int(epoch[i + 1]), int(d[i])
        n = delta // STEP - 1
        g = {
            "gap_id": gap_id_of(t0), "t0": t0, "t1": t1,
            "start_utc": iso(t0), "end_utc": iso(t1),
            "delta_seconds": delta, "missing_m5_bars": n, "duration_class": duration_class(n),
            "partition_start": partition_of(t0), "partition_end": partition_of(t1),
            # Motif identity follows the protocol: last candle before the gap + delta.
            "last_candle_tod_s": t0 % 86400,
            # B2 eligibility window uses the first missing bucket and first candle after.
            "gap_start_tod_s": (t0 + STEP) % 86400,
            "gap_end_tod_s": t1 % 86400,
        }
        g["b1"] = delta > B1_MIN_DELTA and covers_full_saturday(t0, t1)
        g["b2_candidate"] = (B2_MIN <= delta <= B2_MAX and in_b2_window(g["gap_start_tod_s"])
                             and in_b2_window(g["gap_end_tod_s"]))
        gaps.append(g)
    return gaps


def retry(fn):
    err = None
    for k in range(RETRIES):
        r = fn()
        if r is not None:
            return r, None
        err = None
        time.sleep(1.5 * (k + 1))
    return None, "request failed after retries"


def valid_tick_buckets(mt5, t0, t1):
    start = t0 + STEP
    counts = {}
    cur = start
    while cur < t1:
        end = min(cur + TICK_CHUNK, t1)
        res, err = retry(lambda: mt5.copy_ticks_range(SYMBOL, utc(cur), utc(end), mt5.COPY_TICKS_ALL))
        if res is None:
            return None, f"ticks {iso(cur)}..{iso(end)}: {mt5.last_error()}"
        if len(res):
            ms = res["time_msc"]
            sel = (ms >= cur * 1000) & (ms < end * 1000) & (res["bid"] > 0) & (res["ask"] >= res["bid"])
            idx = (ms[sel] // 1000 - start) // STEP
            for k, c in zip(*np.unique(idx, return_counts=True)):
                counts[int(k)] = counts.get(int(k), 0) + int(c)
        cur = end
    return counts, None


def rates_range_n(mt5, bs):
    r = mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_M5, utc(bs), utc(bs + STEP - 1))
    if r is None:
        return None
    return int(sum(1 for x in r if int(x["time"]) == bs))


def rates_from_n(mt5, bs):
    r = mt5.copy_rates_from(SYMBOL, mt5.TIMEFRAME_M5, utc(bs), 1)
    if r is None:
        return None
    return int(sum(1 for x in r if int(x["time"]) == bs))


def verify_gap(mt5, g):
    counts, err = valid_tick_buckets(mt5, g["t0"], g["t1"])
    rows = []
    if counts is None:
        g.update(
            tick_status="UNAVAILABLE",
            c_exclue=False,
            m5_recuperable="NOT_TESTED",
            rates_unstable="NOT_TESTED",
            classification=temporal_class(g),
            verify_note=err,
        )
        return rows

    start = g["t0"] + STEP
    rates_missing = False
    rates_unstable = False
    m5_found_anywhere = False

    for k in range(g["missing_m5_bars"]):
        bs = start + k * STEP
        rr = [rates_range_n(mt5, bs) for _ in range(REPEATS)]
        rf = [rates_from_n(mt5, bs) for _ in range(REPEATS)]
        nv = counts.get(k, 0)

        request_unavailable = any(x is None for x in rr + rf)

        m5_found = any(x is not None and x >= 1 for x in rr + rf)

        # Une instabilité signifie une divergence entre résultats obtenus.
        # Une requête indisponible est un état UNKNOWN, pas une divergence.
        range_values = [x for x in rr if x is not None]
        from_values = [x for x in rf if x is not None]

        inconsistent = (
            len(range_values) > 1 and len(set(range_values)) > 1
        ) or (
            len(from_values) > 1 and len(set(from_values)) > 1
        )

        stable = (
            not request_unavailable
            and not inconsistent
            and len(set(rr)) == 1
            and len(set(rf)) == 1
        )

        if request_unavailable:
            rates_missing = True

        if inconsistent:
            rates_unstable = True
        if m5_found:
            m5_found_anywhere = True
            label = "M5_FOUND"
        elif request_unavailable:
            label = "RATES_UNAVAILABLE"
        elif not stable:
            label = "RATES_UNSTABLE"
        elif nv > 0:
            label = "TICKS_WITHOUT_M5_CANDLE"
        else:
            label = "NO_VALID_TICKS_FOUND"

        rows.append({
            "gap_id": g["gap_id"], "bucket_start_utc": iso(bs), "n_valid_ticks": nv,
            "rates_range_n": rr[0], "rates_range_n_run2": rr[-1],
            "rates_from_n": rf[0], "rates_from_n_run2": rf[-1],
            "rates_stable": stable,
            "interval_label": label,
        })

    labels = [r["interval_label"] for r in rows]
    g["n_valid_tick_buckets"] = sum(1 for r in rows if r["n_valid_ticks"] > 0)
    g["n_no_tick_buckets"] = sum(1 for r in rows if r["n_valid_ticks"] == 0)
    g["n_missing_candle_buckets"] = sum(
        1 for lb in labels if lb in ("TICKS_WITHOUT_M5_CANDLE", "NO_VALID_TICKS_FOUND")
    )
    g["n_ticks_without_m5"] = labels.count("TICKS_WITHOUT_M5_CANDLE")
    g["n_no_valid_ticks"] = labels.count("NO_VALID_TICKS_FOUND")
    # Ne pas transformer une absence de preuve en preuve d'absence.
    if m5_found_anywhere:
        g["m5_recuperable"] = True
    elif rates_missing or rates_unstable:
        g["m5_recuperable"] = "UNKNOWN"
    else:
        g["m5_recuperable"] = False

    if rates_unstable:
        g["rates_unstable"] = True
    elif rates_missing:
        g["rates_unstable"] = "UNKNOWN"
    else:
        g["rates_unstable"] = False

    # Highest-priority stop: one recoverable M5 candle invalidates the CSV export premise,
    # even if another interval's rates request failed or returned inconsistent results.
    if m5_found_anywhere:
        g.update(
            tick_status="DONE_TICKS_FOUND" if g["n_valid_tick_buckets"] else "DONE_NO_TICKS_FOUND",
            c_exclue=False,
            classification="STOP_M5_RECUPERABLE",
            verify_note="au moins une bougie M5 retrouvée hors CSV",
        )
    elif rates_missing or rates_unstable:
        g.update(
            tick_status="UNAVAILABLE", c_exclue=False,
            classification=temporal_class(g),
            verify_note="requête M5 indisponible ou résultats instables",
        )
    elif g["n_ticks_without_m5"] > 0:
        g.update(tick_status="DONE_TICKS_FOUND", c_exclue=False,
                 classification="C", verify_note="")
    else:
        g.update(tick_status="DONE_NO_TICKS_FOUND", c_exclue=True,
                 classification=temporal_class(g), verify_note="")
    return rows


def main():
    if os.path.exists(OUT_DIR) and os.listdir(OUT_DIR):
        raise SystemExit(f"ARRÊT : {OUT_DIR} existe et n'est pas vide (pas d'écrasement).")
    csv_hash = sha256_file(CSV_PATH)
    if csv_hash != EXPECTED_CSV_SHA256:
        raise SystemExit(f"ARRÊT : SHA-256 du CSV inattendu : {csv_hash}")
    epoch = load_epochs()
    if len(epoch) < 2:
        raise SystemExit("ARRÊT : le CSV doit contenir au moins deux horodatages.")
    if np.any(epoch == np.iinfo(np.int64).min):
        raise SystemExit("ARRÊT : horodatage CSV invalide ou manquant.")
    gaps = build_inventory(epoch)

    checks = []
    n_gaps = len(gaps)
    ok_count = n_gaps == EXPECTED_INTERRUPTIONS
    checks.append(f"Interruptions détectées : {n_gaps} (attendu {EXPECTED_INTERRUPTIONS}) -> {'PASS' if ok_count else 'FAIL'}")
    checks.append(f"Segments : {n_gaps + 1}")
    span = (int(epoch[-1]) - int(epoch[0])) // STEP + 1
    miss = sum(g["missing_m5_bars"] for g in gaps)
    ok_span = miss + len(epoch) == span
    checks.append(f"Bougies manquantes {miss} + lignes CSV {len(epoch)} = {miss + len(epoch)} ; pas M5 sur l'étendue : {span} -> {'PASS' if ok_span else 'FAIL'}")
    if not (ok_count and ok_span):
        print("\n".join(checks))
        raise SystemExit("ARRÊT : contrôle de réconciliation en échec (protocole, section 7).")

    for g in gaps:
        g.update(
            tick_status="NOT_TESTED",
            c_exclue=False,
            m5_recuperable="NOT_TESTED",
            rates_unstable="NOT_TESTED",
                 n_valid_tick_buckets="", n_no_tick_buckets="", n_missing_candle_buckets="",
                 n_ticks_without_m5="", n_no_valid_ticks="", verify_note="",
                 classification=temporal_class(g))

    interval_rows = []
    query_info = {}
    if VERIFY_LIST_CSV:
        wanted = pd.read_csv(VERIFY_LIST_CSV)["start_utc"]
        wanted = set(int(pd.Timestamp(x).tz_convert("UTC").timestamp()) if pd.Timestamp(x).tzinfo
                     else int(pd.Timestamp(x, tz="UTC").timestamp()) for x in wanted)
        by_t0 = {g["t0"]: g for g in gaps}
        unknown = [iso(x) for x in wanted if x not in by_t0]
        if unknown:
            raise SystemExit(f"ARRÊT : start_utc absents de l'inventaire : {unknown}")
        import MetaTrader5 as mt5
        ok = mt5.initialize(path=TERMINAL_PATH) if TERMINAL_PATH else mt5.initialize()
        if not ok:
            raise SystemExit(f"initialize a échoué : {mt5.last_error()}")
        try:
            if not mt5.symbol_select(SYMBOL, True):
                raise SystemExit(f"symbole {SYMBOL} introuvable : {mt5.last_error()}")
            ti = mt5.terminal_info()
            query_info = {"queried_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                          "mt5_package_version": getattr(mt5, "__version__", "?"),
                          "terminal_name": getattr(ti, "name", "?"), "terminal_build": getattr(ti, "build", "?")}
            for n, t0 in enumerate(sorted(wanted), 1):
                g = by_t0[t0]
                print(f"  vérification {n}/{len(wanted)} : {g['gap_id']} ({g['missing_m5_bars']} intervalles)")
                interval_rows.extend(verify_gap(mt5, g))
        finally:
            mt5.shutdown()

    # contrôle attendu sur les deux événements C connus (si présents dans la liste vérifiée)
    by_id = {g["gap_id"]: g for g in gaps}
    present = [k for k in EXPECTED_C_EVENTS if k in by_id and by_id[k]["tick_status"] != "NOT_TESTED"]
    expected_c_check_failed = False
    if len(present) == len(EXPECTED_C_EVENTS):
        good = all(by_id[k]["classification"] == "C"
                   and (by_id[k]["n_ticks_without_m5"], by_id[k]["n_no_valid_ticks"]) == EXPECTED_C_EVENTS[k]
                   for k in present)
        expected_c_check_failed = not good
        checks.append(f"Événements C attendus (26 intervalles avec ticks, 106 sans) -> {'PASS' if good else 'FAIL'}")
    elif VERIFY_LIST_CSV:
        checks.append("Événements C attendus : non évalué (les deux interruptions ne sont pas dans la liste vérifiée)")
    checks.append(f"Interruptions vérifiées : {sum(1 for g in gaps if g['tick_status'] != 'NOT_TESTED')} sur {n_gaps}")
    stops = [g["gap_id"] for g in gaps if g["classification"] == "STOP_M5_RECUPERABLE"]
    checks.append(f"m5_recuperable (condition d'arrêt) : {len(stops)} {stops if stops else ''}")
    unstable_gaps = [g["gap_id"] for g in gaps if g.get("rates_unstable") is True]
    checks.append(f"Résultats M5 instables : {len(unstable_gaps)} {unstable_gaps if unstable_gaps else ''}")

    os.makedirs(OUT_DIR, exist_ok=True)
    cols = ["gap_id", "start_utc", "end_utc", "delta_seconds", "missing_m5_bars", "duration_class",
            "partition_start", "partition_end", "last_candle_tod_s", "gap_start_tod_s", "gap_end_tod_s",
            "b1", "b2_candidate", "tick_status", "n_valid_tick_buckets", "n_no_tick_buckets", "n_missing_candle_buckets",
            "n_ticks_without_m5", "n_no_valid_ticks", "classification", "c_exclue", "m5_recuperable",
            "rates_unstable", "verify_note"]
    inv = os.path.join(OUT_DIR, "S1-A_gap_inventory.csv")
    with open(inv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(gaps)
    icols = ["gap_id", "bucket_start_utc", "n_valid_ticks", "rates_range_n", "rates_range_n_run2",
             "rates_from_n", "rates_from_n_run2", "rates_stable", "interval_label"]
    itv = os.path.join(OUT_DIR, "S1-A_annex_interval_level.csv")
    with open(itv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=icols)
        w.writeheader()
        w.writerows(interval_rows)
    meta = {
        "script_sha256": sha256_file(os.path.abspath(__file__)),
        "input_csv_sha256": csv_hash, "symbol": SYMBOL,
        "python": platform.python_version(), "pandas": pd.__version__, "numpy": np.__version__,
        "valid_tick_filter": "bid > 0 and ask >= bid, time_msc inside the 5-minute bucket",
        "rates_methods": "copy_rates_range (exact M5 interval) and copy_rates_from (exact M5 timestamp), each repeated "
                         f"{REPEATS} times independently",
        "b2_motifs": B2_MOTIFS, "b2_tolerance_s": B2_TOLERANCE, "partitions": PARTITIONS,
        "verify_list_csv": VERIFY_LIST_CSV, **query_info,
    }
    with open(os.path.join(OUT_DIR, "S1-A_annex_metadata.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    with open(os.path.join(OUT_DIR, "S1-A_annex_checks.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(checks) + "\n")
    with open(os.path.join(OUT_DIR, "SHA256SUMS.txt"), "w", encoding="utf-8") as f:
        for name in sorted(os.listdir(OUT_DIR)):
            if name != "SHA256SUMS.txt":
                f.write(f"{sha256_file(os.path.join(OUT_DIR, name))}  {name}\n")
    print("\n".join(checks))
    print(f"\nSorties écrites dans {OUT_DIR}")
    cls = pd.Series([g["classification"] for g in gaps]).value_counts()
    print("Classification (provisoire si B2_PENDING) :\n" + cls.to_string())
    if stops:
        raise SystemExit("ARRÊT S1-A : au moins une bougie M5 absente du CSV a été retrouvée dans MT5. Les fichiers de preuve sont conservés ; ne pas lancer les mesures de sensibilité.")
    if expected_c_check_failed:
        raise SystemExit("ARRÊT S1-A : les décomptes des deux événements C connus ne correspondent pas aux preuves attendues. Les fichiers sont conservés pour diagnostic.")


if __name__ == "__main__":
    main()


