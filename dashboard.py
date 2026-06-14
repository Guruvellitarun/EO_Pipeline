"""
E&O Inventory Executive Dashboard
===================================
Production-grade Plotly Dash dashboard for Excess & Obsolete inventory reporting.
Connects to the Star Schema output from etl_eo_pipeline.py.

Run:
    python dashboard.py
Then open:  http://localhost:8050

Author  : Senior BI Architect
Version : 1.0.0
"""

from __future__ import annotations
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from dash import Dash, dcc, html, Input, Output, callback
import dash_bootstrap_components as dbc

# ─────────────────────────────────────────────
#  PATHS  — adjust if your folder is different
# ─────────────────────────────────────────────
BASE        = Path(__file__).parent
FACT_PATH   = BASE / "output"    / "Fact_E_and_O.csv"
ENTITY_PATH = BASE / "dim_tables" / "Entity_Mapping.xlsx"
CAL_PATH    = BASE / "dim_tables" / "Calendar_Tbl.xlsx"
PROD_PATH   = BASE / "dim_tables" / "Product_Hierarchy.xlsb"

# ─────────────────────────────────────────────
#  COLOUR PALETTE  (medical-device / corporate)
# ─────────────────────────────────────────────
C = {
    "bg"       : "#0D1117",   # near-black canvas
    "surface"  : "#161B22",   # card surface
    "border"   : "#21262D",   # subtle border
    "accent"   : "#2F81F7",   # Smith & Nephew blue
    "excess"   : "#F78166",   # warm coral → Excess
    "obsolete" : "#D2A8FF",   # soft violet  → Obsolete
    "positive" : "#3FB950",   # green  → favourable MoM
    "negative" : "#F85149",   # red    → unfavourable MoM
    "text"     : "#E6EDF3",   # primary text
    "muted"    : "#8B949E",   # secondary text
    "grid"     : "#21262D",   # chart grid lines
}

FONT = "Inter, -apple-system, BlinkMacSystemFont, sans-serif"


# ═══════════════════════════════════════════════════════════════════════════════
#  DATA LOADING & JOINING
# ═══════════════════════════════════════════════════════════════════════════════

def load_data() -> pd.DataFrame:
    """
    Load the fact table and join all three dimension tables.
    Returns one enriched DataFrame used by every chart in the dashboard.
    """
    # ── Fact ──────────────────────────────────────────────────────────────────
    fact = pd.read_csv(FACT_PATH, dtype={"Entity_Code": str, "SKU": str})
    fact["Period"]      = fact["Period"].astype(int)
    fact["Fiscal_Year"] = fact["Fiscal_Year"].astype(int)

    # ── Dim Entity ────────────────────────────────────────────────────────────
    entity = pd.read_excel(ENTITY_PATH, dtype=str)
    entity.columns = entity.columns.str.strip()
    entity = entity.rename(columns={
        "Entity Code" : "Entity_Code",
        "Entity Name" : "Entity_Name",
        "Country"     : "Country",
        "2024 Region" : "Region",
        "2024 Cluster": "Cluster",
    })

    # ── Dim Calendar (month-end rows only) ────────────────────────────────────
    cal = pd.read_excel(CAL_PATH, dtype=str)
    cal = cal[cal["IS_LAST_OF_MTH"] == "Y"].copy()
    cal = cal[["FISCL_PRD_NUM", "FISCL_PRD_SHRT_NAME", "FISCL_YR_NUM",
               "FISCL_YR_MTH_NUM", "MTH_NAME", "MTH_SHRT_NAME"]].copy()
    cal = cal.rename(columns={
        "FISCL_PRD_NUM"       : "Period",
        "FISCL_PRD_SHRT_NAME" : "Period_Label",
        "FISCL_YR_NUM"        : "Fiscal_Year",
        "FISCL_YR_MTH_NUM"    : "Yr_Mth_Num",
        "MTH_NAME"            : "Month_Name",
        "MTH_SHRT_NAME"       : "Month_Short",
    })
    cal["Period"]      = cal["Period"].astype(int)
    cal["Fiscal_Year"] = cal["Fiscal_Year"].astype(int)
    cal["Yr_Mth_Num"]  = cal["Yr_Mth_Num"].astype(int)
    cal = cal.drop_duplicates(subset=["Period", "Fiscal_Year"])

    # ── Dim Product ───────────────────────────────────────────────────────────
    prod = pd.read_excel(PROD_PATH, engine="pyxlsb",
                         usecols=["SKU", "SKU_DESCRIPTION", "FRANCHISE",
                                  "BUSINESS_UNIT", "SEGMENT", "BRAND_FAMILY"])
    prod = prod.drop_duplicates(subset=["SKU"])
    prod["SKU"] = prod["SKU"].astype(str).str.strip().str.upper()

    # ── Join ──────────────────────────────────────────────────────────────────
    df = (fact
          .merge(entity, on="Entity_Code", how="left")
          .merge(cal,    on=["Period", "Fiscal_Year"], how="left")
          .merge(prod,   on="SKU", how="left"))

    # Fill unmapped dim values
    for col in ["Region", "Cluster", "Country", "Entity_Name"]:
        df[col] = df[col].fillna("Unknown")
    for col in ["BUSINESS_UNIT", "SEGMENT", "BRAND_FAMILY", "SKU_DESCRIPTION"]:
        df[col] = df[col].fillna("Unclassified")
    df["Month_Short"] = df["Month_Short"].fillna(df["Period"].astype(str))

    return df


DF = load_data()

# ── Slicer option lists ────────────────────────────────────────────────────────
ALL_REGIONS   = sorted(DF["Region"].unique())
ALL_COUNTRIES = sorted(DF["Country"].unique())
ALL_BUS       = sorted(DF["BUSINESS_UNIT"].unique())
ALL_BRANDS    = sorted(DF["BRAND_FAMILY"].unique())
ALL_SKUS      = sorted(DF["SKU"].unique())
ALL_TYPES     = sorted(DF["Type"].unique())
ALL_PERIODS   = sorted(DF["Period"].unique())
ALL_YEARS     = sorted(DF["Fiscal_Year"].unique())


# ═══════════════════════════════════════════════════════════════════════════════
#  KPI CALCULATION HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def kpi_current(df: pd.DataFrame) -> float:
    return float(df["EO_USD"].sum())

def kpi_previous(df: pd.DataFrame, df_full: pd.DataFrame) -> float:
    """Previous period = max period in selected context minus one step."""
    cur_period = int(df["Period"].max()) if not df.empty else 0
    cur_year   = int(df["Fiscal_Year"].max()) if not df.empty else 0
    prev = df_full[
        (df_full["Fiscal_Year"] == cur_year) &
        (df_full["Period"] == cur_period - 1)
    ]
    # carry over the same entity / type / product filters by using
    # the same entity codes and type that are present in current df
    entity_codes = df["Entity_Code"].unique()
    types        = df["Type"].unique()
    prev = prev[prev["Entity_Code"].isin(entity_codes) & prev["Type"].isin(types)]
    return float(prev["EO_USD"].sum())

def kpi_mom_pct(current: float, previous: float) -> float | None:
    if previous == 0:
        return None
    return (current - previous) / abs(previous)

def kpi_eo_pct(df: pd.DataFrame) -> float | None:
    total_stock = float(df["Total_Stock"].sum())
    excess_qty  = float(df["Excess_Qty"].sum())
    if total_stock == 0:
        return None
    return excess_qty / total_stock

def fmt_usd(v: float) -> str:
    if v >= 1_000_000:
        return f"${v/1_000_000:.2f}M"
    if v >= 1_000:
        return f"${v/1_000:.1f}K"
    return f"${v:,.0f}"

def fmt_pct(v: float | None) -> str:
    if v is None:
        return "N/A"
    return f"{v*100:+.1f}%"


# ═══════════════════════════════════════════════════════════════════════════════
#  CHART BUILDERS
# ═══════════════════════════════════════════════════════════════════════════════

CHART_LAYOUT = dict(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor ="rgba(0,0,0,0)",
    font_color   =C["text"],
    font_family  =FONT,
    margin       =dict(l=16, r=16, t=40, b=16),
    legend=dict(bgcolor="rgba(0,0,0,0)", font_color=C["muted"]),
    xaxis=dict(gridcolor=C["grid"], tickfont_color=C["muted"], title_font_color=C["muted"]),
    yaxis=dict(gridcolor=C["grid"], tickfont_color=C["muted"], title_font_color=C["muted"]),
)


def fig_trend(df: pd.DataFrame) -> go.Figure:
    """Line chart — E&O USD over periods, split by Type."""
    grp = (df.groupby(["Period", "Month_Short", "Type"], as_index=False)["EO_USD"].sum())
    grp = grp.sort_values("Period")

    fig = go.Figure()
    color_map = {"Excess": C["excess"], "Obsolete": C["obsolete"]}
    for t in grp["Type"].unique():
        sub = grp[grp["Type"] == t]
        fig.add_trace(go.Scatter(
            x=sub["Month_Short"], y=sub["EO_USD"],
            mode="lines+markers",
            name=t,
            line=dict(color=color_map.get(t, C["accent"]), width=2.5),
            marker=dict(size=7),
            hovertemplate=f"<b>{t}</b><br>Period: %{{x}}<br>E&O: $%{{y:,.0f}}<extra></extra>",
        ))

    fig.update_layout(
        title=dict(text="E&O Trend by Period", font_size=13, font_color=C["muted"]),
        **CHART_LAYOUT,
    )
    return fig


def fig_region_bar(df: pd.DataFrame) -> go.Figure:
    """Horizontal bar — E&O USD by Region."""
    grp = df.groupby("Region", as_index=False)["EO_USD"].sum().sort_values("EO_USD")
    fig = go.Figure(go.Bar(
        x=grp["EO_USD"], y=grp["Region"],
        orientation="h",
        marker_color=C["accent"],
        marker_line_width=0,
        hovertemplate="<b>%{y}</b><br>E&O: $%{x:,.0f}<extra></extra>",
    ))
    fig.update_layout(
        title=dict(text="E&O by Region", font_size=13, font_color=C["muted"]),
        **CHART_LAYOUT,
    )
    return fig


def fig_type_donut(df: pd.DataFrame) -> go.Figure:
    """Donut — Excess vs Obsolete split."""
    grp = df.groupby("Type", as_index=False)["EO_USD"].sum()
    fig = go.Figure(go.Pie(
        labels=grp["Type"],
        values=grp["EO_USD"],
        hole=0.6,
        marker_colors=[C["excess"], C["obsolete"]],
        textinfo="percent",
        hovertemplate="<b>%{label}</b><br>$%{value:,.0f}<br>%{percent}<extra></extra>",
    ))
    fig.update_layout(
        title=dict(text="Excess vs Obsolete Mix", font_size=13, font_color=C["muted"]),
        showlegend=True,
        **CHART_LAYOUT,
    )
    return fig


def fig_country_bar(df: pd.DataFrame) -> go.Figure:
    """Bar — top countries by E&O USD."""
    grp = (df.groupby(["Country", "Type"], as_index=False)["EO_USD"]
             .sum().sort_values("EO_USD", ascending=False))
    top_countries = grp.groupby("Country")["EO_USD"].sum().nlargest(10).index
    grp = grp[grp["Country"].isin(top_countries)]

    fig = px.bar(
        grp, x="Country", y="EO_USD", color="Type",
        color_discrete_map={"Excess": C["excess"], "Obsolete": C["obsolete"]},
        barmode="stack",
    )
    fig.update_traces(
        hovertemplate="<b>%{x}</b><br>%{data.name}: $%{y:,.0f}<extra></extra>"
    )
    fig.update_layout(
        title=dict(text="Top 10 Countries by E&O $", font_size=13, font_color=C["muted"]),
        **CHART_LAYOUT,
        legend_title_text="",
    )
    return fig


def fig_bu_bar(df: pd.DataFrame) -> go.Figure:
    """Bar — E&O USD by Business Unit."""
    grp = (df.groupby(["BUSINESS_UNIT", "Type"], as_index=False)["EO_USD"]
             .sum().sort_values("EO_USD", ascending=False))
    fig = px.bar(
        grp, x="BUSINESS_UNIT", y="EO_USD", color="Type",
        color_discrete_map={"Excess": C["excess"], "Obsolete": C["obsolete"]},
        barmode="group",
    )
    fig.update_traces(
        hovertemplate="<b>%{x}</b><br>%{data.name}: $%{y:,.0f}<extra></extra>"
    )
    fig.update_layout(
        title=dict(text="E&O by Business Unit", font_size=13, font_color=C["muted"]),
        **CHART_LAYOUT,
        legend_title_text="",
        xaxis_title="",
    )
    return fig


def fig_brand_treemap(df: pd.DataFrame) -> go.Figure:
    """Treemap — BU → Segment → Brand → E&O USD."""
    grp = (df.groupby(["BUSINESS_UNIT", "SEGMENT", "BRAND_FAMILY"], as_index=False)
             ["EO_USD"].sum())
    grp = grp[grp["EO_USD"] > 0]

    fig = px.treemap(
        grp,
        path=[px.Constant("All"), "BUSINESS_UNIT", "SEGMENT", "BRAND_FAMILY"],
        values="EO_USD",
        color="EO_USD",
        color_continuous_scale=[[0, C["surface"]], [0.5, C["accent"]], [1, C["excess"]]],
    )
    fig.update_traces(
        hovertemplate="<b>%{label}</b><br>E&O: $%{value:,.0f}<extra></extra>",
        textfont_size=12,
    )
    fig.update_layout(
        title=dict(text="Product Hierarchy — BU → Segment → Brand", font_size=13, font_color=C["muted"]),
        coloraxis_showscale=False,
        **CHART_LAYOUT,
    )
    return fig


def fig_sku_table(df: pd.DataFrame) -> go.Figure:
    """Table — top SKUs with all KPIs."""
    grp = (df.groupby(["SKU", "SKU_DESCRIPTION", "BUSINESS_UNIT", "SEGMENT", "Type"], as_index=False)
             .agg(EO_USD=("EO_USD", "sum"), Excess_Qty=("Excess_Qty", "sum"), Total_Stock=("Total_Stock", "sum"))
             .sort_values("EO_USD", ascending=False)
             .head(20))

    grp["E&O %"]  = (grp["Excess_Qty"] / grp["Total_Stock"].replace(0, float("nan")) * 100).round(1)
    grp["EO_USD"] = grp["EO_USD"].apply(lambda x: f"${x:,.0f}")

    fig = go.Figure(go.Table(
        header=dict(
            values=["<b>SKU</b>", "<b>Description</b>", "<b>BU</b>",
                    "<b>Segment</b>", "<b>Type</b>", "<b>E&O USD</b>",
                    "<b>Excess Qty</b>", "<b>E&O %</b>"],
            fill_color=C["border"],
            font=dict(color=C["text"], size=11),
            align="left",
            height=32,
        ),
        cells=dict(
            values=[grp["SKU"], grp["SKU_DESCRIPTION"], grp["BUSINESS_UNIT"],
                    grp["SEGMENT"], grp["Type"], grp["EO_USD"],
                    grp["Excess_Qty"], grp["E&O %"].apply(lambda x: f"{x:.1f}%" if pd.notna(x) else "N/A")],
            fill_color=C["surface"],
            font=dict(color=C["text"], size=10),
            align="left",
            height=28,
        ),
    ))
    tbl_layout = {k: v for k, v in CHART_LAYOUT.items() if k != "margin"}
    fig.update_layout(
        title=dict(text="Top 20 SKUs by E&O Value", font_size=13, font_color=C["muted"]),
        margin=dict(l=0, r=0, t=40, b=0),
        **tbl_layout,
    )
    return fig


# ═══════════════════════════════════════════════════════════════════════════════
#  LAYOUT HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def kpi_card(title: str, value: str, delta: str = "", delta_positive: bool = True,
             card_id: str = "") -> html.Div:
    delta_color = C["positive"] if delta_positive else C["negative"]
    h3_style = {"color": C["text"], "fontSize": "28px", "fontWeight": "700",
                "margin": "0 0 4px 0", "fontVariantNumeric": "tabular-nums"}
    h3 = html.H3(value, id=card_id, style=h3_style) if card_id else html.H3(value, style=h3_style)
    return html.Div([
        html.P(title, style={"color": C["muted"], "fontSize": "11px",
                              "margin": "0 0 6px 0", "textTransform": "uppercase",
                              "letterSpacing": "0.08em"}),
        h3,
        html.Span(delta, style={"color": delta_color, "fontSize": "13px",
                                "fontWeight": "500"}) if delta else html.Span(),
    ], style={
        "backgroundColor": C["surface"],
        "border"         : f"1px solid {C['border']}",
        "borderRadius"   : "8px",
        "padding"        : "20px 24px",
        "flex"           : "1",
        "minWidth"       : "180px",
    })


def slicer_label(text: str) -> html.P:
    return html.P(text, style={"color": C["muted"], "fontSize": "11px",
                                "margin": "12px 0 4px 0",
                                "textTransform": "uppercase", "letterSpacing": "0.06em"})


def chart_card(children) -> html.Div:
    return html.Div(children, style={
        "backgroundColor": C["surface"],
        "border"         : f"1px solid {C['border']}",
        "borderRadius"   : "8px",
        "padding"        : "8px",
    })


# ═══════════════════════════════════════════════════════════════════════════════
#  APP LAYOUT
# ═══════════════════════════════════════════════════════════════════════════════

app = Dash(
    __name__,
    external_stylesheets=[dbc.themes.BOOTSTRAP,
                           "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap"],
    title="E&O Inventory Dashboard",
)

# ── Sidebar ───────────────────────────────────────────────────────────────────
sidebar = html.Div([
    html.Div([
        html.Div("E&O", style={"color": C["accent"], "fontWeight": "700",
                               "fontSize": "18px", "letterSpacing": "-0.02em"}),
        html.Div("Inventory Report", style={"color": C["muted"], "fontSize": "11px"}),
    ], style={"marginBottom": "28px"}),

    # ── Period slicers ────────────────────────────────────────────────────────
    slicer_label("Fiscal Year"),
    dcc.Dropdown(id="sl-year",
        options=[{"label": str(y), "value": y} for y in ALL_YEARS],
        value=ALL_YEARS[-1] if ALL_YEARS else None,
        clearable=False,
        style={"backgroundColor": C["border"], "color": C["text"],
               "border": "none", "fontSize": "13px"},
    ),

    slicer_label("Period"),
    dcc.Dropdown(id="sl-period",
        options=[{"label": f"P{p:02d}", "value": p} for p in ALL_PERIODS],
        multi=True, placeholder="All periods",
        style={"backgroundColor": C["border"], "fontSize": "13px"},
    ),

    slicer_label("Type"),
    dcc.Checklist(id="sl-type",
        options=[{"label": f"  {t}", "value": t} for t in ALL_TYPES],
        value=ALL_TYPES,
        inputStyle={"marginRight": "6px", "accentColor": C["accent"]},
        labelStyle={"color": C["text"], "fontSize": "13px",
                    "display": "flex", "alignItems": "center", "marginBottom": "4px"},
    ),

    html.Hr(style={"borderColor": C["border"], "margin": "16px 0"}),

    # ── Geography slicers ─────────────────────────────────────────────────────
    slicer_label("Region"),
    dcc.Dropdown(id="sl-region",
        options=[{"label": r, "value": r} for r in ALL_REGIONS],
        multi=True, placeholder="All regions",
        style={"backgroundColor": C["border"], "fontSize": "13px"},
    ),

    slicer_label("Country"),
    dcc.Dropdown(id="sl-country",
        options=[{"label": c, "value": c} for c in ALL_COUNTRIES],
        multi=True, placeholder="All countries",
        style={"backgroundColor": C["border"], "fontSize": "13px"},
    ),

    html.Hr(style={"borderColor": C["border"], "margin": "16px 0"}),

    # ── Product slicers ───────────────────────────────────────────────────────
    slicer_label("Business Unit"),
    dcc.Dropdown(id="sl-bu",
        options=[{"label": b, "value": b} for b in ALL_BUS],
        multi=True, placeholder="All BUs",
        style={"backgroundColor": C["border"], "fontSize": "13px"},
    ),

    slicer_label("Brand Family"),
    dcc.Dropdown(id="sl-brand",
        options=[{"label": b, "value": b} for b in ALL_BRANDS],
        multi=True, placeholder="All brands",
        style={"backgroundColor": C["border"], "fontSize": "13px"},
    ),

    slicer_label("SKU"),
    dcc.Dropdown(id="sl-sku",
        options=[{"label": s, "value": s} for s in ALL_SKUS],
        multi=True, placeholder="All SKUs",
        style={"backgroundColor": C["border"], "fontSize": "13px"},
    ),

    html.Hr(style={"borderColor": C["border"], "margin": "20px 0"}),
    html.P("Smith & Nephew — Internal Use Only",
           style={"color": C["muted"], "fontSize": "10px", "textAlign": "center"}),

], style={
    "width"           : "240px",
    "minWidth"        : "240px",
    "backgroundColor" : C["surface"],
    "borderRight"     : f"1px solid {C['border']}",
    "padding"         : "24px 16px",
    "overflowY"       : "auto",
    "height"          : "100vh",
    "position"        : "sticky",
    "top"             : "0",
    "fontFamily"      : FONT,
})

# ── Main area ─────────────────────────────────────────────────────────────────
main_area = html.Div([

    # ── Header ────────────────────────────────────────────────────────────────
    html.Div([
        html.Div([
            html.H1("Excess & Obsolete Inventory",
                    style={"color": C["text"], "fontSize": "20px",
                           "fontWeight": "700", "margin": "0",
                           "letterSpacing": "-0.02em"}),
            html.P(id="header-subtitle",
                   style={"color": C["muted"], "fontSize": "13px", "margin": "2px 0 0 0"}),
        ]),
        html.Div(id="last-refresh",
                 style={"color": C["muted"], "fontSize": "11px", "textAlign": "right"}),
    ], style={"display": "flex", "justifyContent": "space-between",
              "alignItems": "flex-start", "marginBottom": "24px"}),

    # ── KPI Cards ─────────────────────────────────────────────────────────────
    html.Div(id="kpi-row", style={"display": "flex", "gap": "12px",
                                   "marginBottom": "20px", "flexWrap": "wrap"}),

    # ── Row 1: Trend + Donut ──────────────────────────────────────────────────
    html.Div([
        html.Div(chart_card(dcc.Graph(id="fig-trend",   config={"displayModeBar": False})),
                 style={"flex": "2", "minWidth": "0"}),
        html.Div(chart_card(dcc.Graph(id="fig-donut",   config={"displayModeBar": False})),
                 style={"flex": "1", "minWidth": "220px"}),
    ], style={"display": "flex", "gap": "12px", "marginBottom": "12px"}),

    # ── Row 2: Country Bar + BU Bar ───────────────────────────────────────────
    html.Div([
        html.Div(chart_card(dcc.Graph(id="fig-country", config={"displayModeBar": False})),
                 style={"flex": "1", "minWidth": "0"}),
        html.Div(chart_card(dcc.Graph(id="fig-region",  config={"displayModeBar": False})),
                 style={"flex": "1", "minWidth": "0"}),
    ], style={"display": "flex", "gap": "12px", "marginBottom": "12px"}),

    # ── Row 3: Treemap ────────────────────────────────────────────────────────
    html.Div([
        html.Div(chart_card(dcc.Graph(id="fig-treemap", config={"displayModeBar": False},
                                      style={"height": "340px"})),
                 style={"flex": "2", "minWidth": "0"}),
        html.Div(chart_card(dcc.Graph(id="fig-bu",      config={"displayModeBar": False},
                                      style={"height": "340px"})),
                 style={"flex": "1", "minWidth": "0"}),
    ], style={"display": "flex", "gap": "12px", "marginBottom": "12px"}),

    # ── Row 4: SKU Table ──────────────────────────────────────────────────────
    chart_card(dcc.Graph(id="fig-sku-table", config={"displayModeBar": False})),

], style={
    "flex"       : "1",
    "padding"    : "24px 28px",
    "overflowY"  : "auto",
    "fontFamily" : FONT,
    "minWidth"   : "0",
})

# ── Root layout ───────────────────────────────────────────────────────────────
app.layout = html.Div([sidebar, main_area], style={
    "display"        : "flex",
    "backgroundColor": C["bg"],
    "minHeight"      : "100vh",
    "fontFamily"     : FONT,
})


# ═══════════════════════════════════════════════════════════════════════════════
#  CALLBACK — ALL CHARTS UPDATE TOGETHER
# ═══════════════════════════════════════════════════════════════════════════════

@callback(
    Output("header-subtitle",  "children"),
    Output("last-refresh",     "children"),
    Output("kpi-row",          "children"),
    Output("fig-trend",        "figure"),
    Output("fig-donut",        "figure"),
    Output("fig-country",      "figure"),
    Output("fig-region",       "figure"),
    Output("fig-treemap",      "figure"),
    Output("fig-bu",           "figure"),
    Output("fig-sku-table",    "figure"),
    Input("sl-year",    "value"),
    Input("sl-period",  "value"),
    Input("sl-type",    "value"),
    Input("sl-region",  "value"),
    Input("sl-country", "value"),
    Input("sl-bu",      "value"),
    Input("sl-brand",   "value"),
    Input("sl-sku",     "value"),
)
def update_all(year, periods, types, regions, countries, bus, brands, skus):
    # ── Apply filters ─────────────────────────────────────────────────────────
    df = DF.copy()

    if year:
        df = df[df["Fiscal_Year"] == year]
    if periods:
        df = df[df["Period"].isin(periods)]
    if types:
        df = df[df["Type"].isin(types)]
    if regions:
        df = df[df["Region"].isin(regions)]
    if countries:
        df = df[df["Country"].isin(countries)]
    if bus:
        df = df[df["BUSINESS_UNIT"].isin(bus)]
    if brands:
        df = df[df["BRAND_FAMILY"].isin(brands)]
    if skus:
        df = df[df["SKU"].isin(skus)]

    # ── KPI metrics ───────────────────────────────────────────────────────────
    current   = kpi_current(df)
    previous  = kpi_previous(df, DF[DF["Fiscal_Year"] == year] if year else DF)
    mom_abs   = current - previous
    mom_pct   = kpi_mom_pct(current, previous)
    eo_pct    = kpi_eo_pct(df)

    mom_pos   = mom_abs >= 0
    # For inventory, growth is typically bad (more E&O = worse)
    mom_color = not mom_pos   # green = decrease, red = increase

    subtitle = (f"FY{year}" if year else "All Years") + \
               (f" · P{min(periods):02d}–P{max(periods):02d}" if periods and len(periods) > 1
                else f" · P{periods[0]:02d}" if periods else " · All Periods")

    refresh = f"Data loaded: {len(df):,} rows"

    # ── Build KPI cards ───────────────────────────────────────────────────────
    kpi_cards = [
        kpi_card("E&O Current Period",  fmt_usd(current),
                 delta="", delta_positive=True),
        kpi_card("E&O Previous Period", fmt_usd(previous),
                 delta="", delta_positive=True),
        kpi_card("MoM Growth",          fmt_usd(mom_abs),
                 delta=fmt_pct(mom_pct), delta_positive=mom_color),
        kpi_card("E&O % of Stock",
                 f"{eo_pct*100:.1f}%" if eo_pct is not None else "N/A",
                 delta="Excess Qty / Total Stock", delta_positive=True),
    ]

    # ── Charts ────────────────────────────────────────────────────────────────
    return (
        subtitle,
        refresh,
        kpi_cards,
        fig_trend(df),
        fig_type_donut(df),
        fig_country_bar(df),
        fig_region_bar(df),
        fig_brand_treemap(df),
        fig_bu_bar(df),
        fig_sku_table(df),
    )


# ═══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import webbrowser, threading, time

    def _open():
        time.sleep(1.4)
        webbrowser.open("http://localhost:8050")

    threading.Thread(target=_open, daemon=True).start()
    print("\n" + "═" * 55)
    print("  E&O Dashboard starting…")
    print("  Open your browser at:  http://localhost:8050")
    print("  Press  Ctrl + C  to stop the server")
    print("═" * 55 + "\n")

    app.run(debug=False, port=8050)
