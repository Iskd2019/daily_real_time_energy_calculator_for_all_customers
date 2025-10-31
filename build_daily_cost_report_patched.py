import os
import glob
import argparse
from typing import List, Optional
import pandas as pd
import numpy as np

# ------------------------------
# Helpers
# ------------------------------
def find_first_existing(df: pd.DataFrame, candidates: List[str]) -> Optional[str]:
    lower_cols = {c.lower(): c for c in df.columns}
    for cand in candidates:
        if cand.lower() in lower_cols:
            return lower_cols[cand.lower()]
    return None

def parse_prices_wide(paths: List[str]) -> pd.DataFrame:
    """
    Parse ERCOT-style wide price files with columns: Date, Hour, Interval, and LZ_*.
    Returns long DF with ['timestamp','SettlementPoint','price_per_kwh'].
    """
    frames = []
    for p in paths:
        if not os.path.exists(p):
            print(f"[WARN] Price file not found: {p}")
            continue
        try:
            df = pd.read_csv(p)
        except Exception:
            df = pd.read_csv(p, low_memory=False)

        if not {"Date","Hour","Interval"}.issubset(df.columns):
            print(f"[WARN] Skipping price file without Date/Hour/Interval: {p}")
            continue

        lz_cols = [c for c in df.columns if c.upper().startswith("LZ_")]
        if not lz_cols:
            print(f"[WARN] Skipping price file without any LZ_* columns: {p}")
            continue

        long_df = df.melt(
            id_vars=["Date","Hour","Interval"],
            value_vars=lz_cols,
            var_name="SettlementPoint",
            value_name="price_mwh"
        )

        ts_date = pd.to_datetime(long_df["Date"], errors="coerce")
        he = pd.to_numeric(long_df["Hour"], errors="coerce").fillna(0).astype(int).clip(lower=0)
        intrvl = pd.to_numeric(long_df["Interval"], errors="coerce").fillna(1).astype(int).clip(1, 4)

        # Treat Hour as Hour Ending (HE): start = HE - 1; minute = (Interval-1)*15
        start_hour = (he - 1).clip(lower=0)
        minute = (intrvl - 1) * 15
        ts = ts_date + pd.to_timedelta(start_hour, unit="h") + pd.to_timedelta(minute, unit="m")

        out = pd.DataFrame({
            "timestamp": ts.dt.floor("15min"),
            "SettlementPoint": long_df["SettlementPoint"].astype(str).str.upper().str.strip(),
            "price_per_kwh": pd.to_numeric(long_df["price_mwh"], errors="coerce") / 1000.0,  # $/MWh -> $/kWh
        }).dropna(subset=["timestamp"])

        frames.append(out)

    if not frames:
        raise ValueError("No usable price data parsed. Ensure files have Date/Hour/Interval + LZ_* columns.")

    prices = pd.concat(frames, ignore_index=True)
    prices = prices.drop_duplicates(subset=["timestamp","SettlementPoint"], keep="last")
    return prices

def read_mapping(path: str) -> pd.DataFrame:
    m = pd.read_excel(path, sheet_name=0)
    esiid_col = find_first_existing(m, ["ESIID", "esiid", "ESI ID", "ESI_ID"])
    zone_col = find_first_existing(m, ["LoadZone", "LOAD_ZONE", "SettlementPoint", "Zone"])
    if esiid_col is None or zone_col is None:
        raise ValueError(f"Could not find ESIID/LoadZone in mapping. Columns: {m.columns.tolist()}")
    m = m.rename(columns={esiid_col: "ESIID", zone_col: "LoadZone"})
    m["ESIID"] = m["ESIID"].astype(str).str.replace("'", "").str.strip()
    m["LoadZone"] = m["LoadZone"].astype(str).str.strip().str.upper()
    return m[["ESIID","LoadZone"]].drop_duplicates()

def parse_usage_file(path: str) -> pd.DataFrame:
    """
    Parse a usage CSV and return: ESIID, timestamp, usage_kwh, revision_dt (NaT if absent).
    """
    try:
        df = pd.read_csv(path)
    except Exception:
        df = pd.read_csv(path, low_memory=False)

    esiid_col = find_first_existing(df, ["ESIID", "esiid", "ESI_ID", "ESI ID"])
    date_col = find_first_existing(df, ["USAGE_DATE", "DATE", "Interval Date", "ServiceDate", "ReadDate"])
    start_col = find_first_existing(df, ["USAGE_START_TIME", "START_TIME", "StartTime", "Interval Start", "Start"])
    dt_col = find_first_existing(df, ["datetime", "timestamp", "Local Time", "Interval Start Datetime", "StartDatetime"])
    usage_col = find_first_existing(df, ["USAGE_KWH", "kWh", "Usage", "VALUE", "Energy", "ACTUAL_USAGE", "Actual_kWh"])
    rev_col = find_first_existing(df, [
        "REVISION_DATE", "RevisionDate", "REVISION DATE",
        "LAST_UPDATED", "LastUpdated", "UpdateTime", "REV_DT"
    ])

    if esiid_col is None:
        raise ValueError(f"ESIID column not found in {path}. Columns: {df.columns.tolist()}")
    if usage_col is None:
        raise ValueError(f"Usage (kWh) column not found in {path}. Columns: {df.columns.tolist()}")

    df = df.rename(columns={esiid_col: "ESIID", usage_col: "usage_kwh"})
    df["ESIID"] = df["ESIID"].astype(str).str.replace("'", "").str.strip()

    # Build timestamp
    if dt_col:
        if dt_col != "timestamp":
            df = df.rename(columns={dt_col: "timestamp"})
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", infer_datetime_format=True)
    elif date_col and start_col:
        combo = df[date_col].astype(str).str.strip() + " " + df[start_col].astype(str).str.strip()
        df["timestamp"] = pd.to_datetime(combo, errors="coerce", infer_datetime_format=True)
    elif date_col:
        df["timestamp"] = pd.to_datetime(df[date_col], errors="coerce", infer_datetime_format=True)
    else:
        raise ValueError(f"Could not build timestamp for {path}. Need datetime OR (date + start time).")

    df["timestamp"] = df["timestamp"].dt.floor("15min")
    df["usage_kwh"] = pd.to_numeric(df["usage_kwh"], errors="coerce")

    # Parse revision date (optional)
    if rev_col:
        df = df.rename(columns={rev_col: "revision_dt"})
        df["revision_dt"] = pd.to_datetime(df["revision_dt"], errors="coerce", infer_datetime_format=True)
    else:
        df["revision_dt"] = pd.NaT

    return df[["ESIID","timestamp","usage_kwh","revision_dt"]].dropna(subset=["timestamp","usage_kwh"])

def read_usage_recursive(root: str, pattern: str) -> pd.DataFrame:
    """
    Recursively read all CSVs under `root` whose filename matches `pattern`, e.g. 'IntervalData *.csv'.
    Resolve conflicts by choosing the row with the most-recent revision_dt per (ESIID, timestamp).
    Rows with missing revision_dt are treated as older than any valid revision_dt.
    Ties on revision_dt are broken by keeping the last occurrence in read order.
    """
    search = os.path.join(root, "**", pattern)
    files = sorted(glob.glob(search, recursive=True))
    if not files:
        raise FileNotFoundError(f"No usage files matched: {search}")

    frames = []
    for p in files:
        frames.append(parse_usage_file(p))
    usage_all = pd.concat(frames, ignore_index=True)

    # Conflict resolution by most recent revision_dt
    # Sort so most recent is last, NaT sorts first with na_position="first"
    usage_all = usage_all.sort_values(
        by=["ESIID", "timestamp", "revision_dt"],
        ascending=[True, True, True],
        na_position="first"
    )
    # Keep the last row per (ESIID, timestamp) => the newest revision_dt
    usage = usage_all.drop_duplicates(subset=["ESIID","timestamp"], keep="last").reset_index(drop=True)

    # Done – only one usage per ESIID/timestamp remains
    return usage

def compute_daily_reports(usage: pd.DataFrame, prices: pd.DataFrame, mapping: pd.DataFrame,
                          filter_complete_days: bool=False) -> pd.DataFrame:
    usage = usage.merge(mapping, on="ESIID", how="left")

    missing_zone = usage["LoadZone"].isna().sum()
    if missing_zone:
        print(f"[WARN] {missing_zone} usage rows have no LoadZone mapping; those intervals won’t find prices.")

    usage["LoadZone"] = usage["LoadZone"].str.upper()
    prices["SettlementPoint"] = prices["SettlementPoint"].str.upper()

    merged = usage.merge(
        prices.rename(columns={"SettlementPoint":"LoadZone"}),
        on=["timestamp","LoadZone"],
        how="left"
    )

    merged["date"] = merged["timestamp"].dt.date

    if filter_complete_days:
        day_ok = merged.groupby("date")["price_per_kwh"].apply(lambda s: s.notna().all())
        complete_dates = set(day_ok[day_ok].index)
        before, after = merged["date"].nunique(), len(complete_dates)
        print(f"[INFO] Filtered to complete-price days: {after}/{before} days kept.")
        merged = merged[merged["date"].isin(complete_dates)]

    merged["interval_cost"] = merged["usage_kwh"] * merged["price_per_kwh"]

    daily = (merged.groupby(["date","ESIID"], as_index=False)
                    .agg(daily_usage_kwh=("usage_kwh","sum"),
                         daily_cost_usd=("interval_cost","sum")))

    totals = (daily.groupby("date", as_index=False)["daily_cost_usd"]
                    .sum()
                    .rename(columns={"daily_cost_usd":"total_daily_cost_usd"}))

    daily = daily.merge(totals, on="date", how="left")
    daily["cost_share"] = np.where(
        daily["total_daily_cost_usd"] > 0,
        daily["daily_cost_usd"] / daily["total_daily_cost_usd"],
        np.nan
    )
    daily = daily.sort_values(["date","ESIID"]).reset_index(drop=True)
    # Export ESIID as excel-friendly string
    daily["ESIID"] = "'" + daily["ESIID"].astype(str)
    return daily

def write_master_outputs(daily: pd.DataFrame, out_root: str):
    os.makedirs(out_root, exist_ok=True)
    master_csv = os.path.join(out_root, "daily_cost_by_esiid.csv")
    master_xlsx = os.path.join(out_root, "daily_cost_by_esiid.xlsx")

    daily.to_csv(master_csv, index=False)
    with pd.ExcelWriter(master_xlsx, engine="xlsxwriter") as writer:
        daily.to_excel(writer, index=False, sheet_name="DailyCost")
        totals = (daily.groupby("date", as_index=False)["daily_cost_usd"]
                        .sum()
                        .rename(columns={"daily_cost_usd":"total_daily_cost_usd"}))
        totals.to_excel(writer, index=False, sheet_name="DailyTotals")
    print(f"[OK] Master CSV:  {master_csv}")
    print(f"[OK] Master XLSX: {master_xlsx}")

def write_daily_split_by_year_month(daily: pd.DataFrame, out_root: str):
    """
    Create folders ...\YYYY\MM and write:
      - one CSV per day: YYYY-MM-DD_daily_report.csv  (all ESIIDs for that day)
      - MonthlyTotals.csv in each MM folder (date + total_daily_cost_usd)
    """
    daily["year"] = pd.to_datetime(daily["date"]).dt.year
    daily["month"] = pd.to_datetime(daily["date"]).dt.month

    # Write daily files
    for (y, m, d), sub in daily.groupby([ "year", "month", "date" ]):
        ym_dir = os.path.join(out_root, f"{y:04d}", f"{m:02d}")
        os.makedirs(ym_dir, exist_ok=True)
        out_csv = os.path.join(ym_dir, f"{d}_daily_report.csv")
        sub_out = sub[["date","ESIID","daily_usage_kwh","daily_cost_usd","total_daily_cost_usd","cost_share"]]
        sub_out.to_csv(out_csv, index=False)

    # Write monthly totals
    monthly_totals = (daily.groupby(["year","month","date"], as_index=False)["daily_cost_usd"]
                           .sum()
                           .rename(columns={"daily_cost_usd":"total_daily_cost_usd"}))
    for (y, m), sub in monthly_totals.groupby(["year","month"]):
        ym_dir = os.path.join(out_root, f"{y:04d}", f"{m:02d}")
        os.makedirs(ym_dir, exist_ok=True)
        mt_csv = os.path.join(ym_dir, "MonthlyTotals.csv")
        sub[["date","total_daily_cost_usd"]].sort_values("date").to_csv(mt_csv, index=False)

def main():
    ap = argparse.ArgumentParser(description="Build combined daily cost report and split by year/month.")
    ap.add_argument("--usage-root", required=True, help="Root folder to recursively scan for usage files")
    ap.add_argument("--usage-pattern", default="IntervalData*.csv", help="Filename pattern to match usage CSVs (default: 'IntervalData *.csv')")
    ap.add_argument("--price-files", nargs="+", required=True, help="Price CSVs (Date/Hour/Interval + LZ_* columns)")
    ap.add_argument("--mapping", required=True, help="ESIID->LoadZone Excel file")
    ap.add_argument("--out-root", required=True, help="Output root folder (Reports will be created here)")
    ap.add_argument("--filter-complete-days", action="store_true", help="Keep only days where every used interval has matching price")
    args = ap.parse_args()

    prices = parse_prices_wide(args.price_files)
    mapping = read_mapping(args.mapping)
    usage = read_usage_recursive(args.usage_root, args.usage_pattern)

    daily = compute_daily_reports(usage, prices, mapping, filter_complete_days=args.filter_complete_days)

    # 1) Master combined outputs
    write_master_outputs(daily, args.out_root)

    # 2) Split into YYYY\MM with daily CSVs + monthly totals
    write_daily_split_by_year_month(daily, args.out_root)

    print({
        "rows": int(len(daily)),
        "dates": int(daily["date"].nunique()),
        "esiids": int(daily["ESIID"].nunique())
    })

if __name__ == "__main__":
    pd.options.mode.copy_on_write = True
    main()