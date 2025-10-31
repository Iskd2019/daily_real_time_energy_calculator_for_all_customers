#!/usr/bin/env python3
#python "C:\Users\usr_p013\Desktop\SMT_Data_Cleaning\parse_smt_intervaldata_per_esiid.py" "C:\Users\usr_p013\Desktop\SMT_Data_Cleaning" -o "C:\Users\usr_p013\Desktop\SMT_Data_Cleaning\Cleaned"

"""
Parse ERCOT SMT IntervalData *.lse* (multi-meter/day) and write one CSV per ESIID.
De-duplicate: for the same ESIID + interval start, keep the row with the *latest* REVISION_DATE.

Output columns:
  ESIID,USAGE_DATE,REVISION_DATE,USAGE_START_TIME,USAGE_END_TIME,
  USAGE_KWH,ESTIMATED_ACTUAL,CONSUMPTION_SURPLUSGENERATION
"""

import re
import argparse
from pathlib import Path
from datetime import datetime, timedelta
import pandas as pd

OUT_COLS = [
    "ESIID","USAGE_DATE","REVISION_DATE","USAGE_START_TIME","USAGE_END_TIME",
    "USAGE_KWH","ESTIMATED_ACTUAL","CONSUMPTION_SURPLUSGENERATION"
]

def parse_revision_from_filename(name: str) -> str:
    m = re.search(r"IntervalData(\d{14})", name)
    if not m:
        return ""
    ts = datetime.strptime(m.group(1), "%Y%m%d%H%M%S")
    return ts.strftime("%m/%d/%Y %H:%M:%S")

def parse_smt_files(paths):
    all_rows = []

    for path in paths:
        path = Path(path)
        esiid = None
        day_start = None
        rev_from_line = None
        values = []

        def flush_block():
            nonlocal esiid, day_start, rev_from_line, values
            if esiid is None or day_start is None or not values:
                esiid = None; day_start = None; rev_from_line = None; values = []
                return

            revision = rev_from_line or parse_revision_from_filename(path.name)
            esiid_excel = f"'{esiid}"  # Excel-safe text

            vals = (values + [""] * 96)[:96]
            for i, val in enumerate(vals):
                start_ts = day_start + timedelta(minutes=15*i)
                end_ts = start_ts + timedelta(minutes=15)
                all_rows.append({
                    "ESIID": esiid_excel,
                    "USAGE_DATE": start_ts.strftime("%m/%d/%Y"),
                    "REVISION_DATE": revision,
                    "USAGE_START_TIME": start_ts.strftime("%H:%M"),
                    "USAGE_END_TIME": end_ts.strftime("%H:%M"),
                    "USAGE_KWH": val,
                    "ESTIMATED_ACTUAL": "A",
                    "CONSUMPTION_SURPLUSGENERATION": "Consumption",
                })

            esiid = None; day_start = None; rev_from_line = None; values = []

        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for raw in f:
                line = raw.strip()
                if not line:
                    continue
                parts = [p.strip() for p in line.split(",")]
                rec = parts[0]

                if rec == "00000001":
                    # New meter-day block
                    flush_block()
                    esiid = parts[1] if len(parts) > 1 else None
                    if len(parts) > 3 and parts[3]:
                        try:
                            day_start = datetime.strptime(parts[3], "%Y%m%d%H%M%S")
                        except Exception:
                            day_start = None
                    values = []

                elif rec == "00000004":
                    # Revision timestamp (YYYYMMDDHHMMSS)
                    if len(parts) > 1 and parts[1]:
                        try:
                            ts = datetime.strptime(parts[1], "%Y%m%d%H%M%S")
                            rev_from_line = ts.strftime("%m/%d/%Y %H:%M:%S")
                        except Exception:
                            pass

                elif rec.startswith("100000"):
                    # Four quarter-hour values at 1,4,7,10
                    for idx in (1, 4, 7, 10):
                        values.append(parts[idx] if len(parts) > idx else "")

        flush_block()

    df = pd.DataFrame(all_rows, columns=OUT_COLS)
    if df.empty:
        return df

    # --- De-duplication: keep latest revision per ESIID + interval start ---
    # Plain ESIID for grouping
    df["esiid_plain"] = df["ESIID"].astype(str).str.lstrip("'")
    # Interval start datetime
    df["start_dt"] = pd.to_datetime(
        df["USAGE_DATE"] + " " + df["USAGE_START_TIME"],
        format="%m/%d/%Y %H:%M",
        errors="coerce"
    )
    # Revision timestamp
    df["REVISION_DT"] = pd.to_datetime(df["REVISION_DATE"], format="%m/%d/%Y %H:%M:%S", errors="coerce")

    # Sort so the latest revision is last
    df.sort_values(["esiid_plain", "start_dt", "REVISION_DT"], inplace=True)
    # Drop duplicates, keeping the latest revision per ESIID+interval
    df = df.drop_duplicates(subset=["esiid_plain", "start_dt"], keep="last")

    # Restore order and columns, keep ESIID with leading apostrophe
    df = df.sort_values(["esiid_plain", "start_dt"]).drop(columns=["esiid_plain", "start_dt", "REVISION_DT"])
    return df[OUT_COLS]

def yyyymmdd(mmddyyyy: str) -> str:
    return datetime.strptime(mmddyyyy, "%m/%d/%Y").strftime("%Y%m%d")

def main():
    ap = argparse.ArgumentParser(description="Parse SMT IntervalData *.lse* and write one CSV per ESIID (dedup by latest revision).")
    ap.add_argument("root", help="Root folder to scan recursively")
    ap.add_argument("-o", "--outdir", default=None, help="Output directory (default: root)")
    ap.add_argument("--pattern", default="*IntervalData*.lse*",
                    help="Glob pattern (default: *IntervalData*.lse*)")
    args = ap.parse_args()

    root = Path(args.root)
    outdir = Path(args.outdir) if args.outdir else root
    outdir.mkdir(parents=True, exist_ok=True)

    files = sorted(root.rglob(args.pattern))
    if not files:
        print("No files found.")
        return

    print(f"Found {len(files)} file(s). Parsing…")
    df = parse_smt_files(files)
    if df.empty:
        print("Parsed 0 rows.")
        return

    # Write one CSV per ESIID
    for esiid_val, g in df.groupby("ESIID", sort=True):
        esiid_plain = esiid_val.lstrip("'")
        first_date = g["USAGE_DATE"].iloc[0]
        last_date  = g["USAGE_DATE"].iloc[-1]
        start_ymd = yyyymmdd(first_date)
        end_ymd   = yyyymmdd(last_date)

        out_path = outdir / f"IntervalData_{esiid_plain}_{start_ymd}_{end_ymd}.csv"
        g.to_csv(out_path, index=False, encoding="utf-8")
        print(f"Wrote {len(g)} rows -> {out_path.name}")

if __name__ == "__main__":
    main()