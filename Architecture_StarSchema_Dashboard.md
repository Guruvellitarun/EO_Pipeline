# E&O Inventory Reporting — Power BI Architecture Document
## Star Schema Design, Relationships, and Dashboard UX

---

## 1. Star Schema Overview

```
                         ┌──────────────────────────────────┐
                         │         Dim_Calendar              │
                         │  PK: CLNDR_DT_KEY (INT)          │
                         │  ─────────────────────────────── │
                         │  CLNDR_DT          (Date)        │
                         │  FISCL_YR_MTH_NUM  (INT)         │
                         │  FISCL_PRD_NUM     (INT)  ← Period│
                         │  FISCL_YR_NUM      (INT)         │
                         │  FISCL_QTR_NUM     (INT)         │
                         │  MTH_NAME          (Text)        │
                         │  MTH_SHRT_NAME     (Text)        │
                         └──────────────────┬───────────────┘
                                            │ 1
                                            │
              ┌────────────────────────────▼────────────────────────────┐
              │                     Fact_E_and_O                        │
              │  FK: Date_Key     (INT)  → Dim_Calendar[CLNDR_DT_KEY]  │
              │  FK: Entity_Code  (TEXT) → Dim_Entity[Entity Code]     │
              │  FK: SKU          (TEXT) → Dim_Product[SKU]            │
              │  ─────────────────────────────────────────────────────  │
              │  Type          (TEXT)   — 'Excess' | 'Obsolete'        │
              │  Period        (INT)    — 1..12                         │
              │  Fiscal_Year   (INT)    — e.g. 2024                    │
              │  Excess_Qty    (FLOAT)  — units                        │
              │  EO_USD        (FLOAT)  — value in USD                 │
              │  Total_Stock   (FLOAT)  — total inventory on hand      │
              │  Source_File   (TEXT)   — audit / lineage              │
              │  Load_Timestamp(TEXT)   — ETL run time                 │
              └─────────────┬──────────────────────┬────────────────────┘
                            │ M                    │ M
                            │                      │
          ┌─────────────────▼──────────┐ ┌─────────▼──────────────────┐
          │       Dim_Entity            │ │       Dim_Product           │
          │  PK: Entity Code (TEXT)    │ │  PK: SKU (TEXT)            │
          │  ─────────────────────────  │ │  ─────────────────────────  │
          │  Entity Name    (Text)      │ │  SKU_DESCRIPTION  (Text)   │
          │  Country        (Text)      │ │  FRANCHISE        (Text)   │
          │  2024 Region    (Text)      │ │  BUSINESS_UNIT    (Text)   │
          │  2024 Cluster   (Text)      │ │  SEGMENT          (Text)   │
          │                             │ │  SUBSEGMENT1      (Text)   │
          │  Geography Hierarchy:       │ │  SUBSEGMENT2      (Text)   │
          │    Region → Cluster         │ │  BRAND_FAMILY     (Text)   │
          │           → Country         │ │  PRODUCT          (Text)   │
          └─────────────────────────────┘ │  SUBPRODUCT1      (Text)   │
                                          │                             │
                                          │  Product Hierarchy:         │
                                          │  BUSINESS_UNIT              │
                                          │    → SEGMENT                │
                                          │      → BRAND_FAMILY         │
                                          └─────────────────────────────┘
```

---

## 2. Relationship Specifications

| Relationship | From (Many) | To (One) | Cardinality | Cross-Filter | Active |
|---|---|---|---|---|---|
| Fact → Calendar | Fact_E_and_O[Date_Key] | Dim_Calendar[CLNDR_DT_KEY] | Many-to-One (M:1) | Single (→) | ✅ Yes |
| Fact → Entity | Fact_E_and_O[Entity_Code] | Dim_Entity[Entity Code] | Many-to-One (M:1) | Single (→) | ✅ Yes |
| Fact → Product | Fact_E_and_O[SKU] | Dim_Product[SKU] | Many-to-One (M:1) | Single (→) | ✅ Yes |

### Cross-Filter Direction Rationale
- All three relationships use **Single direction** (Dim → Fact only).
- This prevents ambiguous filter propagation across dimension tables.
- Bidirectional cross-filter is NOT used here; it would allow slicers on
  `Dim_Entity` to incorrectly filter `Dim_Product` (and vice versa) through
  the fact table — causing silent over-filtering bugs in matrix visuals.

---

## 3. Date_Key Calculated Column (Fact Table)

Add this as a DAX Calculated Column in `Fact_E_and_O`:

```dax
Date_Key =
VAR _yr   = Fact_E_and_O[Fiscal_Year]
VAR _mth  = Fact_E_and_O[Period]
VAR _last =
    DAY( DATE( _yr, _mth + 1, 1 ) - 1 )
RETURN
    IF(
        ISBLANK( _yr ) || ISBLANK( _mth ),
        BLANK(),
        _yr * 10000 + _mth * 100 + _last
    )
```

This produces integer keys like `20241231` (Dec 2024) that align with
`Dim_Calendar[CLNDR_DT_KEY]`.

---

## 4. Dim_Product De-duplication Strategy

The Product Hierarchy table has **514,020 rows** but only **~512,147 unique SKUs**.
The ~1,873 duplicates arise from multi-level hierarchy expansions (e.g. a SKU
appears in SUBPRODUCT1 and SUBPRODUCT2 rows). Handle before loading into Power BI:

**Option A — Power Query (recommended):**
```
= Table.Distinct(ProductHierarchy, {"SKU"})
```
Keep the first row per SKU after sorting by hierarchy level descending
so the most granular classification is retained.

**Option B — Python (pre-process):**
```python
df_prod = df_prod.sort_values('SUBPRODUCT1').drop_duplicates(subset='SKU', keep='last')
```

---

## 5. Dashboard UX/UI Layout — Executive View

### Page 1: Executive Summary

```
┌─────────────────────────────────────────────────────────────────────┐
│  E&O INVENTORY REPORT          [Year-Period ▼] [Region ▼] [Type ▼] │
│                                                                       │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌────────────┐ │
│  │ Current Mo.  │ │ Previous Mo. │ │ MoM Growth   │ │  E&O %     │ │
│  │  $12.4M      │ │  $11.8M      │ │  +$0.6M      │ │  4.2%      │ │
│  │  KPI Card    │ │  KPI Card    │ │  ↑ +5.1%     │ │  of Stock  │ │
│  └──────────────┘ └──────────────┘ └──────────────┘ └────────────┘ │
│                                                                       │
│  ┌─────────────────────────────────┐  ┌──────────────────────────┐  │
│  │  E&O Trend by Period (Line)     │  │  E&O by Region (Bar)     │  │
│  │  ─ Excess   ─ Obsolete          │  │  ██ US   ██ EMEA         │  │
│  │  [12-month rolling sparkline]   │  │  ██ APAC ██ Emerging     │  │
│  └─────────────────────────────────┘  └──────────────────────────┘  │
│                                                                       │
│  ┌──────────────────────────────────────────────────────────────────┐│
│  │  MoM Comparison Matrix                                           ││
│  │  Region | Country | Current Mo | Prev Mo | Growth $ | Growth % | ││
│  │  E&O %  | ─────── | ────────── | ─────── | ──────── | ──────── | ││
│  └──────────────────────────────────────────────────────────────────┘│
└─────────────────────────────────────────────────────────────────────┘
```

### Page 2: Geography Drill-Down

```
┌───────────────────────────────────────────────────────────────────┐
│  GEOGRAPHY VIEW      [BU ▼] [Brand ▼] [SKU ▼] [Country ▼]       │
│                                                                     │
│  ┌─────────────────────────────────────┐  ┌─────────────────────┐ │
│  │  Map Visual: E&O$ by Country        │  │ Decomp Tree /        │ │
│  │  (Bubble size = EO_USD)             │  │ Hierarchy Drill:     │ │
│  │  Color = MoM Growth positive/neg    │  │ Region→Cluster→Country│ │
│  └─────────────────────────────────────┘  └─────────────────────┘ │
│                                                                     │
│  ┌────────────────────────────────────────────────────────────────┐ │
│  │  Clustered Bar: Top 10 Countries by E&O$ (Current Month)      │ │
│  └────────────────────────────────────────────────────────────────┘ │
└───────────────────────────────────────────────────────────────────┘
```

### Page 3: Product Drill-Down

```
┌───────────────────────────────────────────────────────────────────┐
│  PRODUCT VIEW       [Region ▼] [Country ▼] [Period ▼] [Type ▼]   │
│                                                                     │
│  ┌──────────────────────────┐  ┌───────────────────────────────┐  │
│  │  Treemap:                │  │  Line Chart: E&O$ Trend       │  │
│  │  BU → Segment → Brand    │  │  by Business Unit (12 months) │  │
│  │  Size = EO_USD           │  │                               │  │
│  └──────────────────────────┘  └───────────────────────────────┘  │
│                                                                     │
│  ┌────────────────────────────────────────────────────────────────┐ │
│  │  Matrix: BU | Segment | Brand | Current | Prev | Growth | E&O%│ │
│  │  (Expandable row hierarchy, conditional formatting on Growth)  │ │
│  └────────────────────────────────────────────────────────────────┘ │
└───────────────────────────────────────────────────────────────────┘
```

### Slicer Placement Guidance

| Slicer | Page | Position | Type |
|---|---|---|---|
| Year + Period (FISCL_YR_MTH_NUM) | All pages | Top-right header bar | Dropdown / Between |
| Type (Excess / Obsolete) | All pages | Top-right header bar | Toggle / Button |
| Region | Pages 1 & 2 | Left panel | Chiclet |
| Country | Pages 1 & 2 | Left panel | Dropdown |
| Business Unit | Pages 1 & 3 | Left panel | Chiclet |
| Brand / Brand Family | Page 3 | Left panel | Dropdown |
| SKU | Page 3 | Left panel | Search Dropdown |

### Conditional Formatting Rules

- **MoM Growth %:** Green if > 0%, Red if < 0% (invert if increase = bad signal in your org)
- **E&O %:** Traffic light — Green < 2%, Amber 2–5%, Red > 5%
- **Matrix row totals:** Bold, background shade to distinguish from leaf rows

---

## 6. Power Query Transformation Steps (Summary)

The ETL Python script produces `Fact_E_and_O.csv`. In Power Query, apply:

1. **Load CSV** → set `Entity_Code`, `SKU`, `Type` as Text; `Period`, `Fiscal_Year` as Int64.
2. **Add Date_Key column** (replicated in Power Query or use DAX calculated column).
3. **Dim_Calendar filter** → keep only `IS_LAST_OF_MTH = 'Y'` rows for the period-end
   date key join (one row per calendar month per fiscal year).
4. **Dim_Product** → deduplicate on SKU, keep: `SKU`, `FRANCHISE`, `BUSINESS_UNIT`,
   `SEGMENT`, `BRAND_FAMILY`, `PRODUCT`.
5. **Dim_Entity** → use as-is from Entity_Mapping.xlsx.

---

## 7. Performance Optimisation Checklist

- [ ] Disable auto date/time table in Power BI Options (use Dim_Calendar only)
- [ ] Set storage mode to **Import** for all tables (size is manageable)
- [ ] Mark `Dim_Calendar` as a **Date Table** using `CLNDR_DT` column
- [ ] Hide FK columns from Fact table in report view (show only in model view)
- [ ] Enable **Incremental Refresh** on `Fact_E_and_O` keyed on `Fiscal_Year` + `Period`
- [ ] Add **Row-Level Security (RLS)** roles per Region for regional managers
- [ ] Use **Aggregations** if row count exceeds 5M (unlikely here but ready)
