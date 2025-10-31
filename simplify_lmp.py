#!/usr/bin/env python3
"""
ERCOT RTM LZ Price Simplifier
- Input:  rpt.00013061.0000000000000000.RTMLZHBSPP_2025.xlsx  (12 sheets: Jan..Dec)
- Output: LMP2025.csv  (time keys + 5 zone price columns)
python simplify_lmp.py -i rpt.00013061.0000000000000000.RTMLZHBSPP_2025.xlsx -o LMP2025.csv
"""

import argparse
import re
from pathlib import Path
import pandas as pd


ZONES = ["LZ_HOUSTON", "LZ_NORTH", "LZ_SOUTH", "LZ_WEST", "LZ_AEN"]

# Preferred time keys in desired sort/keep order (pre-rename, used upstream)
TIME_PREF = [
    "Delivery Date",
    "Oper Day",
    "Interval Ending",
    "5 Min Interval Ending",
    "Delivery Hour",
    "Delivery Interval",
]


def norm_cols(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize/trim column labels."""
    df = df.copy()
    df.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in df.columns]
    return df


def find_col(cols, *tokens):
    """Return first column whose name contains ALL tokens (case-insensitive)."""
    for c in cols:
        cl = str(c).lower()
        if all(tok.lower() in cl for tok in tokens):
            return c
    return None


def detect_time_cols(df: pd.DataFrame) -> list[str]:
    """Pick time-ish columns, preferring TIME_PREF order."""
    keep = [c for c in TIME_PREF if c in df.columns]
    if keep:
        return keep
    # Fallback: try to auto-detect 1–3 date/time-ish columns
    dt_like = [c for c in df.columns if re.search(r"(date|time|hour|interval|ending|oper)", str(c), re.I)]
    return dt_like[:3]


def coerce_common_types(df: pd.DataFrame) -> None:
    """Best-effort type coercions (in-place)."""
    if "Delivery Date" in df.columns:
        df["Delivery Date"] = pd.to_datetime(df["Delivery Date"], errors="coerce").dt.date
    if "Oper Day" in df.columns:
        df["Oper Day"] = pd.to_datetime(df["Oper Day"], errors="coerce").dt.date
    if "Delivery Hour" in df.columns:
        # Handles strings like "HE 01" or pure ints
        df["Delivery Hour"] = (
            df["Delivery Hour"].astype(str).str.extract(r"(\d+)", expand=False).astype(float)
        )
        # keep as float/int; some workbooks put 24 for HE; adjust only if you need 1–24 vs 0–23
    for cand in ["Interval Ending", "5 Min Interval Ending", "Delivery Time", "Delivery Interval Ending"]:
        if cand in df.columns:
            df[cand] = pd.to_datetime(df[cand], errors="coerce")


def process_workbook(in_path: Path, out_csv: Path) -> None:
    xls = pd.ExcelFile(in_path, engine="openpyxl")
    frames = []

    for sheet_name in xls.sheet_names:
        df = pd.read_excel(xls, sheet_name=sheet_name, engine="openpyxl")
        if df is None or df.empty:
            continue

        df = norm_cols(df)

        # Identify key columns
        col_sp_type = find_col(df.columns, "Settlement", "Point", "Type") or "Settlement Point Type"
        col_sp_name = find_col(df.columns, "Settlement", "Point", "Name") or "Settlement Point Name"
        col_price = (
            find_col(df.columns, "Settlement", "Point", "Price")
            or find_col(df.columns, "Price")
        )

        # Ensure required columns exist in this sheet
        if col_sp_type not in df.columns or col_sp_name not in df.columns or col_price not in df.columns:
            # Sheet not in expected layout; skip
            continue

        # Filter to LZ + requested zones
        sdf = df[df[col_sp_type].astype(str).str.upper() == "LZ"]
        sdf = sdf[sdf[col_sp_name].isin(ZONES)]
        if sdf.empty:
            continue

        # Time keys
        idx_cols = detect_time_cols(sdf)

        # Coerce common types
        coerce_common_types(sdf)

        # Fallback if no obvious time keys
        idx = idx_cols if idx_cols else []
        if not idx:
            sdf["_row"] = range(len(sdf))
            idx = ["_row"]

        # Pivot to wide: one column per zone
        wide = (
            sdf.pivot_table(
                index=idx,
                columns=col_sp_name,
                values=col_price,
                aggfunc="mean",  # if duplicates within interval, take mean (change to 'last' if preferred)
            )
            .reindex(columns=ZONES)
            .reset_index()
        )

        # Add sheet breadcrumb if no explicit date present
        if "Delivery Date" not in wide.columns and "Oper Day" not in wide.columns:
            wide["Sheet"] = sheet_name

        frames.append(wide)

    # Combine months
    if frames:
        out_df = pd.concat(frames, ignore_index=True)
    else:
        # empty fallback with canonical headers
        out_df = pd.DataFrame(columns=[c for c in TIME_PREF] + ZONES)

    # Sort by available preferred time keys (pre-rename)
    sort_cols = [c for c in TIME_PREF if c in out_df.columns]
    if sort_cols:
        out_df = out_df.sort_values(sort_cols).reset_index(drop=True)

    # ---------- NEW: promote Delivery Interval if missing ----------
    if "Delivery Interval" not in out_df.columns and "Interval Ending" in out_df.columns:
        out_df["Delivery Interval"] = out_df["Interval Ending"]

    # ---------- NEW: rename headers for final CSV ----------
    rename_map = {
        "Delivery Date": "Date",
        "Delivery Hour": "Hour",
        "Delivery Interval": "Interval",
    }
    out_df = out_df.rename(columns=rename_map)

    # Recompute keep_cols AFTER rename so printed columns match the CSV
    # Note: keep Oper Day / Interval Ending names as-is (unchanged), plus the 5 zones.
    keep_cols = [c for c in ["Date", "Oper Day", "Interval Ending", "5 Min Interval Ending", "Hour", "Interval"] if c in out_df.columns]
    if "Sheet" in out_df.columns:
        keep_cols.append("Sheet")
    keep_cols += [z for z in ZONES if z in out_df.columns]
    # Only keep columns that exist
    keep_cols = [c for c in keep_cols if c in out_df.columns]

    # Write CSV
    out_df.to_csv(out_csv, index=False)
    print(f"Wrote {out_csv} with {len(out_df):,} rows and columns: {keep_cols}")


def main():
    parser = argparse.ArgumentParser(description="Simplify ERCOT RTM LZ prices into 5 zone columns.")
    parser.add_argument(
        "--input",
        "-i",
        type=Path,
        default=Path("rpt.00013061.0000000000000000.RTMLZHBSPP_2025.xlsx"),
        help="Path to ERCOT RTM LZ workbook (12 monthly sheets).",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=Path("LMP2025.csv"),
        help="Output CSV path.",
    )
    args = parser.parse_args()

    process_workbook(args.input, args.output)


if __name__ == "__main__":
    main()