from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd


PLOTLY_COLORS = [
    "#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c",
    "#0891b2", "#be123c", "#4f46e5", "#65a30d", "#b45309",
    "#0f766e", "#7c3aed", "#0369a1", "#a21caf", "#ca8a04",
]



def _theme_colors(theme: str) -> dict[str, str]:
    if theme == "dark":
        return {
            "paper": "#0f172a",
            "plot": "#0f172a",
            "font": "#e5e7eb",
            "grid": "rgba(148,163,184,0.22)",
            "zero": "rgba(148,163,184,0.28)",
        }
    return {
        "paper": "#ffffff",
        "plot": "#ffffff",
        "font": "#111827",
        "grid": "rgba(107,114,128,0.22)",
        "zero": "rgba(107,114,128,0.28)",
    }


def _write_plotly_html(fig: Any, output_html: Path, theme: str) -> None:
    colors = _theme_colors(theme)
    html = fig.to_html(include_plotlyjs="cdn", full_html=True)
    css = f"""
<style>
  html, body {{
    margin: 0;
    padding: 0;
    background: {colors["paper"]} !important;
    color: {colors["font"]} !important;
  }}
  .plotly-graph-div {{
    background: {colors["paper"]} !important;
  }}
</style>
"""
    if "</head>" in html:
        html = html.replace("</head>", css + "</head>")
    else:
        html = css + html
    output_html.write_text(html, encoding="utf-8")


def _to_et_timestamp(value: Any) -> pd.Timestamp | None:
    """
    UI datetime-local values are timezone-naive, e.g. 2026-06-01T09:30.
    Treat them as America/New_York / ET so comparisons are safe against
    datetime64[ns, America/New_York] series.
    """
    if value is None or value == "":
        return None
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return None
    if ts.tzinfo is None:
        return ts.tz_localize("America/New_York")
    return ts.tz_convert("America/New_York")


def _filter_chart_df(df: pd.DataFrame, config: dict[str, Any]) -> pd.DataFrame:
    out = df.copy()
    if out.empty:
        return out

    out["datetime_et"] = pd.to_datetime(out["datetime_et"], errors="coerce")
    if getattr(out["datetime_et"].dt, "tz", None) is None:
        out["datetime_et"] = out["datetime_et"].dt.tz_localize("America/New_York")
    else:
        out["datetime_et"] = out["datetime_et"].dt.tz_convert("America/New_York")

    start = _to_et_timestamp(config.get("start_datetime"))
    end = _to_et_timestamp(config.get("end_datetime"))

    if start is not None:
        out = out[out["datetime_et"] >= start]
    if end is not None:
        out = out[out["datetime_et"] <= end]

    if config.get("market_hours") == "regular":
        t = out["datetime_et"].dt.strftime("%H:%M:%S")
        out = out[(t >= "09:30:00") & (t <= "16:00:00")]

    return out.sort_values(["instrument_type", "instrument_id", "datetime_et"])


def _instrument_count(df: pd.DataFrame) -> int:
    if df.empty or "instrument_id" not in df.columns:
        return 0
    return int(df["instrument_id"].nunique())


def _build_color_map(df: pd.DataFrame) -> dict[str, str]:
    ids = sorted([str(x) for x in df["instrument_id"].dropna().unique().tolist()])
    return {instrument_id: PLOTLY_COLORS[i % len(PLOTLY_COLORS)] for i, instrument_id in enumerate(ids)}


def _rgba_from_hex(hex_color: str, alpha: float = 0.55) -> str:
    h = hex_color.lstrip("#")
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return f"rgba({r},{g},{b},{alpha})"
    except Exception:
        return f"rgba(75,85,99,{alpha})"


def _display_name(g: pd.DataFrame) -> str:
    if "display_name" in g.columns and not g["display_name"].dropna().empty:
        return str(g["display_name"].dropna().iloc[0])
    if "symbol" in g.columns and not g["symbol"].dropna().empty:
        return str(g["symbol"].dropna().iloc[0])
    if "instrument_id" in g.columns and not g["instrument_id"].dropna().empty:
        return str(g["instrument_id"].dropna().iloc[0])
    return "Instrument"


def _compact_subtitle(df: pd.DataFrame, stock_df: pd.DataFrame, option_df: pd.DataFrame) -> str:
    start = df["datetime_et"].min()
    end = df["datetime_et"].max()
    stock_count = _instrument_count(stock_df)
    option_count = _instrument_count(option_df)
    parts = []
    if stock_count:
        parts.append(f"Stock: {stock_count}")
    if option_count:
        parts.append(f"Option: {option_count}")
    parts.append(f"{start} → {end} ET")
    return " | ".join(parts)


def _single_candlestick_hover(label: str) -> str:
    return (
        f"<b>{label}</b><br>"
        "O: %{open:.4f}<br>"
        "H: %{high:.4f}<br>"
        "L: %{low:.4f}<br>"
        "C: %{close:.4f}<extra></extra>"
    )


def _add_price_traces(
    fig,
    df: pd.DataFrame,
    row: int,
    asset_label: str,
    price_field: str,
    color_map: dict[str, str],
    single_instrument: bool,
) -> None:
    import plotly.graph_objects as go

    groups = list(df.groupby("instrument_id", dropna=False))
    price_field = price_field if price_field in df.columns else "close"

    if single_instrument and groups:
        instrument_id, g = groups[0]
        label = _display_name(g)
        fig.add_trace(
            go.Candlestick(
                x=g["datetime_et"],
                open=g["open"],
                high=g["high"],
                low=g["low"],
                close=g["close"],
                name=label,
                increasing_line_color="#16a34a",
                decreasing_line_color="#dc2626",
                hovertemplate=_single_candlestick_hover(label),
                hoverlabel=dict(namelength=-1),
            ),
            row=row,
            col=1,
            secondary_y=False,
        )
    else:
        for instrument_id, g in groups:
            instrument_id = str(instrument_id)
            label = _display_name(g)
            color = color_map.get(instrument_id, "#2563eb")
            fig.add_trace(
                go.Scatter(
                    x=g["datetime_et"],
                    y=pd.to_numeric(g[price_field], errors="coerce"),
                    mode="lines",
                    name=f"{label} {price_field}",
                    line=dict(color=color, width=2),
                    hovertemplate=f"<b>{label}</b> {price_field}: " + "%{y:.4f}<extra></extra>",
                ),
                row=row,
                col=1,
                secondary_y=False,
            )

    fig.update_yaxes(title_text=f"{asset_label} Price", row=row, col=1, secondary_y=False)


def _add_single_volume_overlay(
    fig,
    df: pd.DataFrame,
    row: int,
    asset_label: str,
    color_map: dict[str, str],
) -> None:
    import plotly.graph_objects as go

    groups = list(df.groupby("instrument_id", dropna=False))
    if not groups or "volume" not in df.columns:
        fig.update_yaxes(title_text="", row=row, col=1, secondary_y=True, showticklabels=False, showgrid=False)
        return

    instrument_id, g = groups[0]
    label = _display_name(g)
    color = _rgba_from_hex(color_map.get(str(instrument_id), "#4b5563"), 0.42)
    fig.add_trace(
        go.Bar(
            x=g["datetime_et"],
            y=pd.to_numeric(g["volume"], errors="coerce"),
            name=f"{label} volume",
            marker_color=color,
            opacity=0.70,
            showlegend=False,
            hovertemplate=f"<b>{label}</b> Volume: " + "%{y:,.0f}<extra></extra>",
        ),
        row=row,
        col=1,
        secondary_y=True,
    )
    fig.update_yaxes(
        title_text=f"{asset_label} Volume",
        row=row,
        col=1,
        secondary_y=True,
        showgrid=False,
        rangemode="tozero",
    )


def _add_volume_lines(
    fig,
    df: pd.DataFrame,
    row: int,
    asset_label: str,
    color_map: dict[str, str],
) -> None:
    import plotly.graph_objects as go

    if df.empty or "volume" not in df.columns:
        return

    for instrument_id, g in df.groupby("instrument_id", dropna=False):
        instrument_id = str(instrument_id)
        label = _display_name(g)
        color = color_map.get(instrument_id, "#2563eb")
        fig.add_trace(
            go.Scatter(
                x=g["datetime_et"],
                y=pd.to_numeric(g["volume"], errors="coerce"),
                mode="lines",
                name=f"{label} volume",
                line=dict(color=color, width=1.7, dash="dot"),
                showlegend=True,
                hovertemplate=f"<b>{label}</b> Volume: " + "%{y:,.0f}<extra></extra>",
            ),
            row=row,
            col=1,
        )
    fig.update_yaxes(title_text=f"{asset_label} Volume", row=row, col=1, rangemode="tozero")


def _area_title(asset_label: str, df: pd.DataFrame, price_field: str, kind: str) -> str:
    count = _instrument_count(df)
    if kind == "price":
        mode = "Candlestick" if count == 1 else f"Lines · {price_field}"
        return f"{asset_label} Price — {mode}"
    return f"{asset_label} Volume"


def build_grapher_html(
    loaded_df: pd.DataFrame,
    output_html: str | Path,
    config: dict[str, Any],
) -> str:
    from plotly.subplots import make_subplots

    output_html = Path(output_html)
    df = _filter_chart_df(loaded_df, config)
    if df.empty:
        raise ValueError("No loaded rows match chart config.")

    selected_ids = set(config.get("instrument_ids") or [])
    if selected_ids:
        df = df[df["instrument_id"].isin(selected_ids)].copy()
    if df.empty:
        raise ValueError("No selected instruments found in loaded data.")

    show_stock_price = bool(config.get("show_stock_price", True))
    show_stock_volume = bool(config.get("show_stock_volume", True))
    show_option_price = bool(config.get("show_option_price", True))
    show_option_volume = bool(config.get("show_option_volume", True))
    price_field = config.get("price_field") or "close"
    theme = (config.get("theme") or "light").lower()
    template = "plotly_dark" if theme == "dark" else "plotly_white"

    stock_df = df[df["instrument_type"] == "stock"].copy()
    option_df = df[df["instrument_type"] == "option"].copy()
    color_map = _build_color_map(df)

    rows: list[dict[str, Any]] = []

    stock_count = _instrument_count(stock_df)
    if not stock_df.empty and show_stock_price:
        rows.append({"asset": "Stock", "kind": "price", "df": stock_df, "secondary": stock_count == 1 and show_stock_volume})
    if not stock_df.empty and show_stock_volume and stock_count > 1:
        rows.append({"asset": "Stock", "kind": "volume", "df": stock_df, "secondary": False})

    option_count = _instrument_count(option_df)
    if not option_df.empty and show_option_price:
        rows.append({"asset": "Option", "kind": "price", "df": option_df, "secondary": option_count == 1 and show_option_volume})
    if not option_df.empty and show_option_volume and option_count > 1:
        rows.append({"asset": "Option", "kind": "volume", "df": option_df, "secondary": False})

    if not rows:
        raise ValueError("No display area selected for loaded data.")

    row_count = len(rows)
    heights = []
    for row in rows:
        if row["kind"] == "price":
            heights.append(0.68 if _instrument_count(row["df"]) == 1 and row["secondary"] else 0.62)
        else:
            heights.append(0.28)
    total = sum(heights)
    row_heights = [h / total for h in heights]

    fig = make_subplots(
        rows=row_count,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.055 if row_count > 1 else 0.03,
        row_heights=row_heights,
        subplot_titles=[_area_title(row["asset"], row["df"], price_field, row["kind"]) for row in rows],
        specs=[[{"secondary_y": bool(row["secondary"])}] for row in rows],
    )

    for idx, row in enumerate(rows, start=1):
        asset = row["asset"]
        panel_df = row["df"]
        count = _instrument_count(panel_df)
        if row["kind"] == "price":
            # Add volume first for single-instrument overlay so price remains visually dominant.
            if row["secondary"] and count == 1:
                _add_single_volume_overlay(fig, panel_df, idx, asset, color_map)
            elif row["secondary"]:
                fig.update_yaxes(title_text="", row=idx, col=1, secondary_y=True, showticklabels=False, showgrid=False)
            _add_price_traces(fig, panel_df, idx, asset, price_field, color_map, single_instrument=(count == 1))
        else:
            _add_volume_lines(fig, panel_df, idx, asset, color_map)

    subtitle = _compact_subtitle(df, stock_df, option_df)

    colors = _theme_colors(theme)
    fig.update_layout(
        title={"text": f"Market Data View<br><sup>{subtitle}</sup>", "x": 0.02, "xanchor": "left"},
        height=max(760, 390 * row_count),
        template=template,
        paper_bgcolor=colors["paper"],
        plot_bgcolor=colors["plot"],
        font=dict(color=colors["font"]),
        hovermode="x unified",
        margin=dict(l=70, r=250, t=105, b=55),
        legend=dict(
            orientation="v",
            yanchor="top",
            y=1,
            xanchor="left",
            x=1.02,
            traceorder="normal",
            font=dict(size=11, color=colors["font"]),
        ),
        bargap=0,
    )
    fig.update_xaxes(gridcolor=colors["grid"], zerolinecolor=colors["zero"])
    fig.update_yaxes(gridcolor=colors["grid"], zerolinecolor=colors["zero"])
    fig.update_xaxes(title_text="Time (ET)", row=row_count, col=1)

    # Disable Plotly candlestick range sliders on every x-axis.
    fig.update_xaxes(rangeslider_visible=False)
    for axis_name in list(fig.layout):
        if str(axis_name).startswith("xaxis"):
            axis = fig.layout[axis_name]
            try:
                axis.rangeslider.visible = False
            except Exception:
                pass

    output_html.parent.mkdir(parents=True, exist_ok=True)
    _write_plotly_html(fig, output_html, theme)
    return str(output_html)
