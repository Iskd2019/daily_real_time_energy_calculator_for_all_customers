# Daily Real-Time Energy Bill Automation

This repository contains a complete pipeline for generating **daily real-time energy bills** for all customers by combining **Smart Meter Texas (SMT)** interval data with **ERCOT Load Zone LMP** price files.  

The system automates every step — from downloading and decrypting SMT data, to cleaning and organizing per-ESIID usage, to matching prices and generating billing reports.

---

## ⚙️ Overview

| Component | Description |
|------------|--------------|
| **Data Source** | Smart Meter Texas (SMT) daily interval data (encrypted, via SFTP) |
| **Price Source** | ERCOT RTM Load Zone price file (weekly updates, NP6-785-ER) |
| **Output** | Daily per-ESIID usage and cost report in CSV format |
| **Language** | Python 3.10+ |
| **OS** | Windows (paths assume `C:\Users\usr_p013\Desktop\...`) |

---

## 🗂️ Folder Layout

```
C:\Users\usr_p013\Desktop\
├─ SMT SFTP Data\
│  ├─ raw SMT files (encrypted)
│  └─ converted_csv\              ← decompressed files
├─ SMT_Data_Cleaning\
│  ├─ parse_smt_intervaldata_per_esiid.py
│  └─ Cleaned\                    ← per-ESIID usage CSVs
└─ test_get_energy_bill\
   ├─ simplify_lmp.py
   ├─ build_daily_cost_report_patched.py
   ├─ LMP\                        ← price CSVs (LMP2023/2024/2025)
   ├─ Cleaned\                    ← copy of per-ESIID usage CSVs
   ├─ Reports\                    ← final billing outputs
   └─ ESIID_and_Load_Zone.xlsx    ← mapping file
```

---

## 🧭 Workflow Summary

### **Step 1 — Download from SMT SFTP**
- Connect via **FileZilla** to:  
  ```
  Host: ftp.smartmetertexas.biz
  Port: 22
  ```
- Download daily interval data (4 files, one per TDSP).  
- Files remain on SMT for ~15 days.

### **Step 2 — Decrypt Files**
- Use **Kleopatra → Decrypt/Verify** with  
  private key: `Peridot Power LLC_0x6A1AA2FC_SECRET.asc`  
  located at `C:\Users\usr_p013\.ssh`
- Save decrypted outputs in the same folder.  
  These become compressed `.csv` files.

### **Step 3 — Decompress & Rename**
At `C:\Users\usr_p013\Desktop\SMT SFTP Data`:
```bash
python unzip_SMT_usage_files.py
```
→ Output:  
`C:\Users\usr_p013\Desktop\SMT SFTP Data\converted_csv`

### **Step 4 — Parse by ESIID**
Move files from `converted_csv` to:
```
C:\Users\usr_p013\Desktop\SMT_Data_Cleaning
```
Then run:
```bash
python "C:\Users\usr_p013\Desktop\SMT_Data_Cleaning\parse_smt_intervaldata_per_esiid.py"        "C:\Users\usr_p013\Desktop\SMT_Data_Cleaning"        -o "C:\Users\usr_p013\Desktop\SMT_Data_Cleaning\Cleaned"
```
Each output CSV corresponds to one **ESIID** and all its usage days.

Copy `Cleaned\` files to:
```
C:\Users\usr_p013\Desktop\test_get_energy_bill\Cleaned
```

### **Step 5 — Update ERCOT LMP Prices (Weekly)**
- Download the latest **RTM Load Zone Price File** from  
  [ERCOT Data Product NP6-785-ER](https://www.ercot.com/mp/data-products/data-product-details?id=NP6-785-ER)
- Place in `test_get_energy_bill\`, then run:
```bash
python simplify_lmp.py -i rpt.00013061.0000000000000000.RTMLZHBSPP_2025.xlsx -o LMP2025.csv
```
Move the output file to:
```
C:\Users\usr_p013\Desktop\test_get_energy_bill\LMP
```

### **Step 6 — Generate Daily Energy Bills**
At `C:\Users\usr_p013\Desktop\test_get_energy_bill`:
```bash
$BASE = "C:\Users\usr_p013\Desktop\test_get_energy_bill"
python "$BASE\build_daily_cost_report_patched.py"        --usage-root "$BASE"        --usage-pattern "IntervalData *.csv"        --price-files "$BASE\LMP\LMP2023.csv" "$BASE\LMP\LMP2024.csv" "$BASE\LMP\LMP2025.csv"        --mapping "$BASE\ESIID_and_Load_Zone.xlsx"        --out-root "$BASE\Reports"
```

✅ **Output:**  
`Reports\daily_cost_by_esiid_YYYYMMDD.csv`  
→ Contains per-meter and total daily consumption & cost.

---

## 📜 Script Descriptions

| Script | Purpose |
|---------|----------|
| **`unzip_SMT_usage_files.py`** | Decompress SMT-provided CSVs from `.gz` or `.zip` |
| **`parse_smt_intervaldata_per_esiid.py`** | Clean & group all usage by ESIID |
| **`simplify_lmp.py`** | Filter ERCOT LMP workbook to essential Load Zone price columns |
| **`build_daily_cost_report_patched.py`** | Combine usage + prices + mapping to compute daily energy cost reports |

---

## 🧩 Dependencies
```bash
pip install pandas openpyxl argparse
```

---

## 🗓️ Maintenance Routine

| Frequency | Action |
|------------|---------|
| **Daily** | Download + decrypt SMT data, rerun Steps 3–6 |
| **Weekly** | Update LMP price file via `simplify_lmp.py` |
| **As Needed** | Update `ESIID_and_Load_Zone.xlsx` when new customers onboard |

---

## 🧾 Deliverables

Final file:  
```
Reports\daily_cost_by_esiid_YYYYMMDD.csv
```

Columns include:
- ESIID  
- Date  
- Energy Used (kWh)  
- Real-Time Price (USD/MWh)  
- Cost (USD)  
- Portfolio totals per day

---

**Author:** Peridot Power LLC – Data Engineering  
**Maintainer:** Alex (Chengrui Liu)  
**Last Updated:** October 2025
