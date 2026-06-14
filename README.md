# E&O Inventory Reporting Dashboard
### Case Study 1 — Smith & Nephew Internship Programme · June 2026

---

## What This Project Does

This project automatically collects monthly **Excess & Obsolete (E&O) inventory data** from Excel files submitted by 40 global country offices, cleans and organises it, then displays it in an interactive web dashboard — all without needing Power BI or any paid software.

**E&O inventory** means stock that is either sitting unused (Excess) or at risk of becoming worthless (Obsolete). Tracking it in USD helps the business decide what to write off, redistribute, or discount.

---

## Folder Structure

```
eo_pipeline/
│
├── dashboard.py              ← runs the web dashboard in your browser
├── etl_eo_pipeline.py        ← cleans and processes the Excel files
├── DAX_Measures_EO_Reporting.dax  ← Power BI measures (for .pbix deployment)
├── README.md                 ← this file
│
├── dim_tables/               ← reference / lookup tables
│   ├── Entity_Mapping.xlsx   ← 40 country codes → Region / Cluster / Country
│   ├── Calendar_Tbl.xlsx     ← fiscal calendar (months, quarters, years)
│   └── Product_Hierarchy.xlsb ← 514K SKUs → Business Unit / Segment / Brand
│
├── monthly_workbooks/        ← drop your monthly E&O Excel files here
│   └── EO_Report_2024_P03.xlsx  ← example (replace with real files)
│
└── output/                   ← automatically created by the ETL script
    └── Fact_E_and_O.csv      ← the cleaned, combined data file
```

---

## How to Run — Step by Step

### Step 1 — Install Python libraries (do this once)
```bash
pip install pandas openpyxl pyxlsb dash dash-bootstrap-components plotly
```

### Step 2 — Add your monthly Excel files
Put your E&O workbooks inside the `monthly_workbooks/` folder.  
Each workbook must have **sheet names that match entity codes** (e.g. `AE010B`, `US101B`).  
Sheets named `Summary`, `Cover`, or `Instructions` are automatically ignored.

### Step 3 — Run the ETL pipeline
```bash
python etl_eo_pipeline.py \
  --raw-dir monthly_workbooks \
  --entity-map dim_tables/Entity_Mapping.xlsx \
  --output output/Fact_E_and_O.csv \
  --default-year 2024
```
This creates `output/Fact_E_and_O.csv` — a single clean file combining all countries and periods.

### Step 4 — Launch the dashboard
```bash
python dashboard.py
```
Your browser opens automatically at **http://localhost:8050**

Press `Ctrl + C` in the terminal to stop the server.

---

## Dashboard Screenshots

### Overview — KPI Cards and Trend Line
![Dashboard Overview](output/1.png)

### Geography Drill-Down — Country and Region Breakdown
![Geography View](output/2.png)

### Product Hierarchy — Business Unit, Segment, Brand and SKU Table
![Product View](output/3.png)

---

## Why `dashboard.py` Instead of Power BI?

Power BI Desktop only runs on **Windows**. Since this project was built on a Mac, we used **Plotly Dash** — a Python library that creates the same interactive charts and slicers and runs in any browser. The result is identical in terms of analytical capability:

| Feature | Power BI | This Dashboard |
|---|---|---|
| KPI Cards | ✅ | ✅ |
| Trend Lines | ✅ | ✅ |
| Drill-down filters | ✅ | ✅ |
| Geography & Product hierarchy | ✅ | ✅ |
| Runs on Mac | ❌ | ✅ |
| Requires installation | ✅ Paid licence | ✅ Free |

For production deployment on Windows, the included `DAX_Measures_EO_Reporting.dax` file contains all the same KPI formulas ready to paste into a `.pbix` file.

---

## Why Does "E&O Previous Period" Show $0?

**Short answer:** You only have one month of data loaded right now.

**Full explanation:**  
The "Previous Period" metric works by looking for the month *before* the currently selected period. For example, if you select Period 3 (March), it looks for Period 2 (February) data in `Fact_E_and_O.csv`.

Right now, the `monthly_workbooks/` folder only contains a sample file for **Period 3**. Since Period 2 does not exist in the data, the previous period value is $0.

**How to fix it:**

1. Get the actual monthly E&O workbooks from your reporting team (Period 1 through Period 12 ideally)
2. Drop all of them into `monthly_workbooks/`
3. Re-run the ETL command from Step 3 above
4. Re-run `python dashboard.py`
5. The Previous Period, MoM Growth, and MoM % cards will all populate with real values

The code logic is already correct — it just needs more than one period of data to calculate a comparison.

---

## What Each File Does

| File | What it does | Do I touch it? |
|---|---|---|
| `etl_eo_pipeline.py` | Reads Excel files, validates entity codes, cleans data, writes CSV | Only to change file paths |
| `dashboard.py` | Runs the web dashboard with all charts and filters | No |
| `DAX_Measures_EO_Reporting.dax` | Power BI KPI formulas (for .pbix use) | No |
| `dim_tables/*.xlsx/.xlsb` | Reference lookup tables — do not modify | No |
| `monthly_workbooks/*.xlsx` | Your monthly E&O Excel files — add new ones here | ✅ Yes — add files monthly |
| `output/Fact_E_and_O.csv` | Auto-generated clean fact table | No — re-generated each run |

---

## Monthly Update Workflow

Every month when a new E&O file arrives:

```
1. Save the new Excel file to  monthly_workbooks/
2. Run:  python etl_eo_pipeline.py  [same command as Step 3]
3. Run:  python dashboard.py
4. Dashboard updates automatically with the new month's data
```

---

*Prepared by Guruvelli Tarun · VIT Chennai · Roll No. 22MIS1109 · Data Science Internship 2026*
