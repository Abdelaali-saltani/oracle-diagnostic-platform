import csv
import sys
from datetime import datetime

CATS = [
    "HIGH_CPU",
    "TABLESPACE_NEAR_CAPACITY",
    "INVALID_OBJECTS",
    "BLOCKING_SESSIONS",
    "LONG_RUNNING_QUERY",
]


def ratio(a, b):
    return None if b == 0 else a / b


def _fmt(value):
    return "  n/a " if value is None else f"{value:6.2f}"


def main(path):
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    counts = {c: dict(TP=0, FP=0, FN=0, TN=0) for c in CATS}
    mttd = {c: [] for c in CATS}
    for row in rows:
        injected = row["injected"].strip()
        detected = {d.strip() for d in row["detected"].split(";") if d.strip()}
        for c in CATS:
            actual, pred = (injected == c), (c in detected)
            key = "TP" if actual and pred else "FN" if actual else "FP" if pred else "TN"
            counts[c][key] += 1
        if injected in CATS and row.get("first_detection_utc") and row.get("injection_start_utc"):
            t0 = datetime.fromisoformat(row["injection_start_utc"])
            t1 = datetime.fromisoformat(row["first_detection_utc"])
            mttd[injected].append((t1 - t0).total_seconds())
    print(f"{'category':28} TP FP FN TN  prec   rec    f1     fpr    mttd_s(mean)")
    for c in CATS:
        k = counts[c]
        p = ratio(k["TP"], k["TP"] + k["FP"])
        rc = ratio(k["TP"], k["TP"] + k["FN"])
        f1 = None if p is None or rc is None or (p + rc) == 0 else 2 * p * rc / (p + rc)
        fpr = ratio(k["FP"], k["FP"] + k["TN"])
        m = sum(mttd[c]) / len(mttd[c]) if mttd[c] else None
        print(
            f"{c:28} {k['TP']:2} {k['FP']:2} {k['FN']:2} {k['TN']:2} "
            f"{_fmt(p)} {_fmt(rc)} {_fmt(f1)} {_fmt(fpr)} {_fmt(m)}"
        )


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "docs/test_reports/test_log.csv")
