# E&O Inventory Reporting — Production Power BI Solution

## Project Structure

```
eo_pipeline/
├── etl_eo_pipeline.py              ← Python ETL pipeline (main deliverable)
├── DAX_Measures_EO_Reporting.dax   ← All KPI DAX measures
├── Architecture_StarSchema_Dashboard.md  ← Star schema & dashboard design
└── README.md                       ← This file
```

---

## Quick Start

### 1. Install Dependencies
```bash
pip install pandas openpyxl pyxlsb
```

### 2. Run the ETL Pipeline
```bash
python etl_eo_pipeline.py \
  --raw-dir   ./monthly_workbooks/ \
  --entity-map ./Entity_Mapping.xlsx \
  --output    ./output/Fact_E_and_O.csv \
  --glob      "*.xlsx" \
  --default-year 2024 \
  --verbose
```

### 3. Load into Power BI
1. Open Power BI Desktop → Get Data → Text/CSV → `Fact_E_and_O.csv`
2. Get Data → Excel → `Entity_Mapping.xlsx` (as `Dim_Entity`)
3. Get Data → Excel → `Calendar_Tbl.xlsx` (as `Dim_Calendar`, filter `IS_LAST_OF_MTH = 'Y'`)
4. Get Data → Excel → `Product_Hierarchy.xlsb` (as `Dim_Product`, deduplicate SKU)
5. Create relationships per the Architecture doc.
6. Add DAX Calculated Column `Date_Key` to `Fact_E_and_O`.
7. Paste all measures from `DAX_Measures_EO_Reporting.dax`.

---

## ETL Pipeline Design

### Entity Sheet Validation (Business Rule 2)
Only sheets matching ALL three criteria are processed:
- Exists in the authoritative `Entity_Mapping.xlsx` code list
- Matches regex `^[A-Z]{2,4}\d{1,4}[A-Z]$`
- Is NOT in the skip list (Summary, Instructions, Cover, etc.)

### Column Normalisation
The pipeline handles real-world header variations:
| Raw Column Name | Canonical Name |
|---|---|
| `SKU`, `Item`, `Item No`, `Material` | `SKU` |
| `Period`, `Month`, `Mth` | `Period` |
| `Excess Qty`, `Excess Inventory` | `Excess_Qty` |
| `E&O $ USD`, `EO USD`, `Value USD` | `EO_USD` |
| `Total Stock`, `On Hand` | `Total_Stock` |
| `Type`, `Category`, `E&O Type` | `Type` |

### Type Classification
- **With Type column:** Normalises values (Excess/Obs/E → Excess, Obsolete/O → Obsolete)
- **Without Type column:** Infers from sheet name suffix (e.g. `AE010B_Excess`)
- **Ambiguous:** Raises ValueError with clear message for manual review

### Duplicate Handling
Natural key = `(Entity_Code, SKU, Period, Fiscal_Year, Type)`.
If the same key appears across correction files, **numeric measures are summed**.

---

## DAX Measures Summary

| Measure | Description |
|---|---|
| `E&O Current Month $ USD` | E&O value for selected period |
| `E&O Previous Month $ USD` | E&O value for period before selected |
| `E&O MoM Growth $ USD` | Signed absolute MoM change |
| `E&O MoM Growth %` | % MoM change (DIVIDE-protected) |
| `E&O Percentage` | Excess Qty / Total Stock |
| `E&O Running Total YTD $ USD` | Cumulative YTD by fiscal year |
| `E&O Dynamic Metric` | Disconnected slicer selector pattern |

All measures respond dynamically to: Year-Period, Region, Country, BU, Brand, SKU, Type.

---

## Data Model (Star Schema)

```
Dim_Calendar (1) ────── (M) Fact_E_and_O (M) ────── (1) Dim_Entity
                                   │ (M)
                                   │
                              (1) Dim_Product
```

- **3 active Many-to-One relationships**, all Single cross-filter direction.
- `Date_Key` (INT, YYYYMMDD) is the FK to `Dim_Calendar[CLNDR_DT_KEY]`.
- `Entity_Code` (TEXT) is the FK to `Dim_Entity[Entity Code]`.
- `SKU` (TEXT) is the FK to `Dim_Product[SKU]`.
