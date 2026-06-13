"""
E&O Inventory ETL Pipeline
===========================
Production-grade ETL to consolidate monthly Excess & Obsolete inventory
Excel workbooks into a single Star-Schema-ready Fact table for Power BI.

Author  : Staff Data Engineer / Senior BI Architect
Version : 1.0.0
"""

from __future__ import annotations

import logging
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Final, Optional

import pandas as pd

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("eo_etl.log", mode="a", encoding="utf-8"),
    ],
)
logger = logging.getLogger("eo_pipeline")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
ENTITY_CODE_PATTERN: Final[re.Pattern] = re.compile(r"^[A-Z]{2,4}\d{1,4}[A-Z]$")
# Regex covers all 40 known entity codes including edge cases like URSP1B (4+1+1).
# Pattern: 2–4 uppercase letters, 1–4 digits, 1 uppercase letter.

# Column aliases — maps raw sheet column names (case-insensitive) → canonical names
COLUMN_ALIAS_MAP: Final[dict[str, str]] = {
    "sku"              : "SKU",
    "item"             : "SKU",
    "item_no"          : "SKU",
    "item no"          : "SKU",
    "material"         : "SKU",
    "period"           : "Period",
    "month"            : "Period",
    "mth"              : "Period",
    "excess_qty"       : "Excess_Qty",
    "excess qty"       : "Excess_Qty",
    "excess inventory" : "Excess_Qty",
    "qty"              : "Excess_Qty",
    "eo_usd"           : "EO_USD",
    "e&o $ usd"        : "EO_USD",
    "e&o usd"          : "EO_USD",
    "eo usd"           : "EO_USD",
    "excess value"     : "EO_USD",
    "value usd"        : "EO_USD",
    "total_stock"      : "Total_Stock",
    "total stock"      : "Total_Stock",
    "on hand"          : "Total_Stock",
    "on_hand"          : "Total_Stock",
    "total inventory"  : "Total_Stock",
    "type"             : "Type",
    "category"         : "Type",
    "e&o type"         : "Type",
    "fiscal_year"      : "Fiscal_Year",
    "fiscal year"      : "Fiscal_Year",
    "year"             : "Fiscal_Year",
    "yr"               : "Fiscal_Year",
}

# Type-value normalisation — maps raw values → canonical 'Excess' | 'Obsolete'
TYPE_NORMALISE_MAP: Final[dict[str, str]] = {
    "excess"    : "Excess",
    "exc"       : "Excess",
    "e"         : "Excess",
    "obsolete"  : "Obsolete",
    "obs"       : "Obsolete",
    "o"         : "Obsolete",
    "obsl"      : "Obsolete",
    "reserve"   : "Obsolete",
}

REQUIRED_OUTPUT_COLS: Final[list[str]] = [
    "Entity_Code",
    "SKU",
    "Period",
    "Fiscal_Year",
    "Type",
    "Excess_Qty",
    "EO_USD",
    "Total_Stock",
    "Source_File",
    "Load_Timestamp",
]


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
@dataclass
class PipelineConfig:
    """All runtime parameters in one place — easy to swap in from a YAML/env."""

    raw_data_dir: Path          # folder containing monthly Excel workbooks
    entity_map_path: Path       # Entity_Mapping.xlsx
    output_path: Path           # destination for Fact_E_and_O.csv
    file_glob: str = "*.xlsx"   # pattern to match source files
    skip_sheets: list[str] = field(
        default_factory=lambda: ["Summary", "Instructions", "Cover", "Lookup",
                                  "Data Dictionary", "README"]
    )
    log_rejected_sheets: bool = True
    infer_type_from_sheet: bool = True   # If no Type col, infer from tab name
    default_fiscal_year: Optional[int] = None  # Fall back if not derivable


# ---------------------------------------------------------------------------
# Entity Loader
# ---------------------------------------------------------------------------
def load_entity_codes(config: PipelineConfig) -> set[str]:
    """
    Load valid Entity Codes from the Entity Mapping dimension table.

    Returns
    -------
    set[str]
        Upper-cased set of valid entity codes (e.g. {'AE010B', 'US101B', ...}).
    """
    logger.info("Loading entity codes from: %s", config.entity_map_path)
    df = pd.read_excel(config.entity_map_path, dtype=str)
    df.columns = df.columns.str.strip()

    # Support both "Entity Code" and "EntityCode" header variants
    col = next(
        (c for c in df.columns if c.replace(" ", "").lower() == "entitycode"),
        None,
    )
    if col is None:
        raise ValueError(
            f"Cannot find 'Entity Code' column in {config.entity_map_path}. "
            f"Found: {df.columns.tolist()}"
        )

    codes = set(df[col].dropna().str.strip().str.upper().tolist())
    logger.info("Loaded %d valid entity codes.", len(codes))
    return codes


# ---------------------------------------------------------------------------
# Sheet Validator
# ---------------------------------------------------------------------------
def is_valid_entity_sheet(
    sheet_name: str,
    valid_codes: set[str],
    skip_names: list[str],
) -> bool:
    """
    Return True only if sheet_name is a valid Entity Code.

    Validation logic (Business Rule 2):
      - Sheet must NOT be in skip_names (case-insensitive).
      - Sheet must exist in the authoritative valid_codes set.
      - As an extra guard, must also match the regex pattern for entity codes.
    """
    normalised = sheet_name.strip().upper()
    if normalised in {s.upper() for s in skip_names}:
        return False
    if normalised not in valid_codes:
        return False
    if not ENTITY_CODE_PATTERN.match(normalised):
        return False
    return True


# ---------------------------------------------------------------------------
# Column Normaliser
# ---------------------------------------------------------------------------
def normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    """
    Map raw/messy column headers → canonical names using COLUMN_ALIAS_MAP.
    Strips whitespace, lowercases for matching, then renames.
    """
    rename_map: dict[str, str] = {}
    for raw_col in df.columns:
        key = str(raw_col).strip().lower()
        if key in COLUMN_ALIAS_MAP:
            rename_map[raw_col] = COLUMN_ALIAS_MAP[key]
    df = df.rename(columns=rename_map)
    # Drop fully null columns
    df = df.dropna(axis=1, how="all")
    # Drop fully null rows
    df = df.dropna(axis=0, how="all")
    return df


# ---------------------------------------------------------------------------
# Type Classifier
# ---------------------------------------------------------------------------
def classify_type(df: pd.DataFrame, sheet_name: str) -> pd.DataFrame:
    """
    Ensures every row has a Type ∈ {'Excess', 'Obsolete'}.

    Strategy:
      1. If 'Type' column exists  → normalise its values.
      2. Else if sheet name contains 'excess' or 'obsolete' → infer.
      3. Else raise ValueError to flag the ambiguous sheet.
    """
    if "Type" in df.columns:
        df["Type"] = (
            df["Type"]
            .astype(str)
            .str.strip()
            .str.lower()
            .map(TYPE_NORMALISE_MAP)
        )
        unmapped = df["Type"].isna().sum()
        if unmapped > 0:
            logger.warning(
                "Sheet '%s': %d rows have unrecognised Type values — will be dropped.",
                sheet_name, unmapped,
            )
            df = df[df["Type"].notna()]
    else:
        # Infer from sheet name suffix / tab convention (e.g. "AE010B_Excess")
        sn_lower = sheet_name.lower()
        if "excess" in sn_lower:
            df["Type"] = "Excess"
        elif "obsolete" in sn_lower or "obs" in sn_lower:
            df["Type"] = "Obsolete"
        else:
            raise ValueError(
                f"Sheet '{sheet_name}' has no 'Type' column and no type keyword "
                "in sheet name. Cannot classify rows as Excess or Obsolete."
            )
    return df


# ---------------------------------------------------------------------------
# Sheet Processor
# ---------------------------------------------------------------------------
def process_sheet(
    df_raw: pd.DataFrame,
    entity_code: str,
    source_file: str,
    fiscal_year: Optional[int],
    load_ts: str,
) -> pd.DataFrame:
    """
    Transform a single raw entity sheet into a clean, typed output frame.

    Steps
    -----
    1. Normalise column names.
    2. Drop header-lookalike rows (numeric SKU guard).
    3. Classify Type.
    4. Enforce required numeric types.
    5. Add surrogate/metadata columns.
    6. Return only REQUIRED_OUTPUT_COLS that exist.

    Parameters
    ----------
    df_raw       : Raw DataFrame read from Excel
    entity_code  : The sheet/tab name (validated Entity Code)
    source_file  : Filename of the source workbook
    fiscal_year  : Year parsed from filename or config default
    load_ts      : ISO-8601 timestamp string for the ETL run

    Returns
    -------
    pd.DataFrame with schema aligned to REQUIRED_OUTPUT_COLS
    """
    if df_raw.empty:
        logger.warning("Sheet '%s' in '%s' is empty — skipping.", entity_code, source_file)
        return pd.DataFrame()

    df = normalise_columns(df_raw.copy())

    # Drop rows where SKU is missing — they're typically sub-totals or blank rows
    if "SKU" not in df.columns:
        logger.warning(
            "Sheet '%s' in '%s': no SKU column after normalisation — skipping.",
            entity_code, source_file,
        )
        return pd.DataFrame()

    df = df[df["SKU"].notna() & (df["SKU"].astype(str).str.strip() != "")]
    # Guard: if SKU looks like a repeated header, drop those rows
    df = df[df["SKU"].astype(str).str.strip().str.upper() != "SKU"]

    # Classify Excess vs Obsolete
    df = classify_type(df, entity_code)

    # ---- Numeric coercion (errors → NaN, later filled to 0) ----
    for num_col in ["Excess_Qty", "EO_USD", "Total_Stock"]:
        if num_col in df.columns:
            df[num_col] = pd.to_numeric(df[num_col], errors="coerce").fillna(0.0)
        else:
            df[num_col] = 0.0

    # ---- Period coercion ----
    if "Period" in df.columns:
        df["Period"] = pd.to_numeric(df["Period"], errors="coerce").astype("Int64")
    else:
        logger.warning(
            "Sheet '%s' in '%s': no Period column — defaulting to NaN.",
            entity_code, source_file,
        )
        df["Period"] = pd.NA

    # ---- Fiscal Year ----
    if "Fiscal_Year" not in df.columns:
        df["Fiscal_Year"] = fiscal_year if fiscal_year else pd.NA
    else:
        df["Fiscal_Year"] = pd.to_numeric(df["Fiscal_Year"], errors="coerce").astype("Int64")

    # ---- Metadata ----
    df["Entity_Code"]     = entity_code.upper()
    df["Source_File"]     = source_file
    df["Load_Timestamp"]  = load_ts

    # ---- SKU standardisation ----
    df["SKU"] = df["SKU"].astype(str).str.strip().str.upper()

    # Retain only canonical output columns that are present
    out_cols = [c for c in REQUIRED_OUTPUT_COLS if c in df.columns]
    return df[out_cols].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Fiscal Year Parser
# ---------------------------------------------------------------------------
def parse_fiscal_year_from_filename(filename: str) -> Optional[int]:
    """
    Extract a 4-digit year from the workbook filename.

    Examples
    --------
    "EO_Report_2024_P03.xlsx"  → 2024
    "2025_January_EO.xlsx"     → 2025
    "EO_Data.xlsx"             → None  (will use config default)
    """
    match = re.search(r"(20\d{2})", filename)
    if match:
        return int(match.group(1))
    return None


# ---------------------------------------------------------------------------
# File Processor
# ---------------------------------------------------------------------------
def process_workbook(
    file_path: Path,
    valid_codes: set[str],
    config: PipelineConfig,
    load_ts: str,
) -> pd.DataFrame:
    """
    Open a single monthly Excel workbook and process all valid entity sheets.

    Parameters
    ----------
    file_path   : Absolute path to the Excel file
    valid_codes : Pre-loaded set of authoritative entity codes
    config      : Pipeline configuration
    load_ts     : ETL run timestamp

    Returns
    -------
    pd.DataFrame consolidating all valid sheets from this workbook.
    """
    logger.info("Processing workbook: %s", file_path.name)
    fiscal_year = parse_fiscal_year_from_filename(file_path.name) or config.default_fiscal_year

    try:
        xl = pd.ExcelFile(file_path, engine="openpyxl")
    except Exception as exc:
        logger.error("Failed to open workbook '%s': %s", file_path.name, exc)
        return pd.DataFrame()

    frames: list[pd.DataFrame] = []
    accepted, rejected = 0, 0

    for sheet_name in xl.sheet_names:
        if is_valid_entity_sheet(sheet_name, valid_codes, config.skip_sheets):
            try:
                df_raw = xl.parse(sheet_name, dtype=str)
                df_clean = process_sheet(
                    df_raw,
                    entity_code=sheet_name.strip().upper(),
                    source_file=file_path.name,
                    fiscal_year=fiscal_year,
                    load_ts=load_ts,
                )
                if not df_clean.empty:
                    frames.append(df_clean)
                    accepted += 1
                    logger.debug("  ✓ '%s': %d rows extracted.", sheet_name, len(df_clean))
            except Exception as exc:
                logger.error("  ✗ Sheet '%s' failed: %s", sheet_name, exc)
                rejected += 1
        else:
            rejected += 1
            if config.log_rejected_sheets:
                logger.debug("  – Skipped non-entity sheet: '%s'", sheet_name)

    logger.info(
        "Workbook '%s': %d entity sheets accepted, %d non-entity sheets skipped.",
        file_path.name, accepted, rejected,
    )

    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


# ---------------------------------------------------------------------------
# Post-processing
# ---------------------------------------------------------------------------
def post_process(df: pd.DataFrame) -> pd.DataFrame:
    """
    Final data quality and enrichment pass on the consolidated fact table.

    Rules applied
    -------------
    - Deduplicate on natural key: (Entity_Code, SKU, Period, Fiscal_Year, Type).
      If duplicates exist, SUM numeric measures (legitimate when multiple source
      files cover the same period due to corrections).
    - Enforce non-negative quantities.
    - Sort for deterministic CSV output.
    """
    if df.empty:
        return df

    key_cols = ["Entity_Code", "SKU", "Period", "Fiscal_Year", "Type"]
    agg_cols = ["Excess_Qty", "EO_USD", "Total_Stock"]

    # Identify metadata cols (take first occurrence per key)
    meta_cols = [c for c in df.columns if c not in key_cols + agg_cols]

    dup_count = df.duplicated(subset=key_cols).sum()
    if dup_count > 0:
        logger.warning(
            "%d duplicate rows detected on natural key — aggregating by SUM.", dup_count
        )
        agg_dict = {col: "sum" for col in agg_cols if col in df.columns}
        meta_dict = {col: "first" for col in meta_cols if col in df.columns}
        df = (
            df.groupby(key_cols, dropna=False)
            .agg({**agg_dict, **meta_dict})
            .reset_index()
        )

    # Non-negative guard
    for col in agg_cols:
        if col in df.columns:
            negative_mask = df[col] < 0
            if negative_mask.any():
                logger.warning(
                    "Column '%s': %d negative values found — clamping to 0.",
                    col, negative_mask.sum(),
                )
                df.loc[negative_mask, col] = 0.0

    # Final sort for stable output
    sort_cols = [c for c in ["Fiscal_Year", "Period", "Entity_Code", "SKU", "Type"]
                 if c in df.columns]
    df = df.sort_values(sort_cols, ignore_index=True)

    return df


# ---------------------------------------------------------------------------
# Main Orchestrator
# ---------------------------------------------------------------------------
def run_pipeline(config: PipelineConfig) -> pd.DataFrame:
    """
    Full ETL pipeline entry point.

    1. Validate config paths.
    2. Load entity codes.
    3. Scan directory for monthly workbooks.
    4. Process each workbook → collect entity-sheet frames.
    5. Concatenate → post-process → validate → write CSV.

    Returns
    -------
    pd.DataFrame — the final fact table (also written to config.output_path).
    """
    load_ts = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    logger.info("=" * 70)
    logger.info("E&O ETL Pipeline started at %s", load_ts)
    logger.info("=" * 70)

    # ---- Guard: paths must exist ----
    if not config.raw_data_dir.is_dir():
        raise FileNotFoundError(f"raw_data_dir not found: {config.raw_data_dir}")
    if not config.entity_map_path.is_file():
        raise FileNotFoundError(f"entity_map_path not found: {config.entity_map_path}")

    config.output_path.parent.mkdir(parents=True, exist_ok=True)

    # ---- Load dimension for validation ----
    valid_codes = load_entity_codes(config)

    # ---- Discover source files ----
    source_files = sorted(config.raw_data_dir.glob(config.file_glob))
    # Exclude temp Excel files (prefixed with ~$)
    source_files = [f for f in source_files if not f.name.startswith("~$")]
    # Exclude the entity mapping and calendar files themselves if in same dir
    source_files = [
        f for f in source_files
        if f.resolve() != config.entity_map_path.resolve()
    ]

    if not source_files:
        logger.warning("No source files matched '%s' in %s", config.file_glob, config.raw_data_dir)
        return pd.DataFrame()

    logger.info("Discovered %d source workbook(s).", len(source_files))

    # ---- Process each workbook ----
    all_frames: list[pd.DataFrame] = []
    for fp in source_files:
        df_wb = process_workbook(fp, valid_codes, config, load_ts)
        if not df_wb.empty:
            all_frames.append(df_wb)

    if not all_frames:
        logger.error("No data extracted from any workbook. Aborting.")
        return pd.DataFrame()

    # ---- Consolidate ----
    logger.info("Consolidating %d workbook frame(s)...", len(all_frames))
    df_fact = pd.concat(all_frames, ignore_index=True)
    logger.info("Raw consolidated rows: %d", len(df_fact))

    # ---- Post-process ----
    df_fact = post_process(df_fact)
    logger.info("Post-processed rows: %d", len(df_fact))

    # ---- Validation summary ----
    _log_quality_summary(df_fact)

    # ---- Write output ----
    df_fact.to_csv(config.output_path, index=False, encoding="utf-8-sig")
    logger.info("Fact table written to: %s", config.output_path)
    logger.info("=" * 70)
    logger.info("E&O ETL Pipeline completed successfully.")
    logger.info("=" * 70)

    return df_fact


def _log_quality_summary(df: pd.DataFrame) -> None:
    """Emit a data-quality summary to the log."""
    logger.info("--- Data Quality Summary ---")
    logger.info("  Total rows        : %d", len(df))
    if "Entity_Code" in df.columns:
        logger.info("  Unique entities   : %d", df["Entity_Code"].nunique())
    if "SKU" in df.columns:
        logger.info("  Unique SKUs       : %d", df["SKU"].nunique())
    if "Type" in df.columns:
        logger.info("  Type distribution :\n%s", df["Type"].value_counts().to_string())
    if "Fiscal_Year" in df.columns:
        logger.info("  Fiscal years      : %s", sorted(df["Fiscal_Year"].dropna().unique().tolist()))
    if "Period" in df.columns:
        logger.info("  Periods present   : %s", sorted(df["Period"].dropna().unique().tolist()))
    null_counts = df.isnull().sum()
    null_counts = null_counts[null_counts > 0]
    if not null_counts.empty:
        logger.warning("  Null counts by column:\n%s", null_counts.to_string())
    logger.info("----------------------------")


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="E&O Inventory ETL Pipeline — consolidates monthly Excel workbooks."
    )
    parser.add_argument(
        "--raw-dir", required=True,
        help="Directory containing monthly E&O Excel workbooks."
    )
    parser.add_argument(
        "--entity-map", required=True,
        help="Path to Entity_Mapping.xlsx (dimension table)."
    )
    parser.add_argument(
        "--output", default="Fact_E_and_O.csv",
        help="Destination path for the output CSV (default: Fact_E_and_O.csv)."
    )
    parser.add_argument(
        "--glob", default="*.xlsx",
        help="File glob to match source workbooks (default: *.xlsx)."
    )
    parser.add_argument(
        "--default-year", type=int, default=None,
        help="Fallback fiscal year when it cannot be parsed from the filename."
    )
    parser.add_argument(
        "--verbose", action="store_true",
        help="Enable DEBUG-level logging."
    )

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    cfg = PipelineConfig(
        raw_data_dir=Path(args.raw_dir),
        entity_map_path=Path(args.entity_map),
        output_path=Path(args.output),
        file_glob=args.glob,
        default_fiscal_year=args.default_year,
    )

    fact_table = run_pipeline(cfg)
    print(f"\nFact table shape: {fact_table.shape}")
    print(fact_table.head(10).to_string())
