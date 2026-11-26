"""
Generador de gráficos PNG en memoria para enviar directamente por Telegram.
Usa backend Agg (sin interfaz gráfica, compatible con Railway/Docker).
"""

import io
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

from .market_scanner import ScanReport
from .technical_analysis import TechnicalSignal

BG_COLOR = "#0f172a"
PANEL_COLOR = "#1e293b"
TEXT_COLOR = "#f8fafc"
MUTED_COLOR = "#94a3b8"
GREEN = "#22c55e"
LIGHT_GREEN = "#4ade80"
RED = "#ef4444"
AMBER = "#f59e0b"
BLUE = "#38bdf8"


def _signal_color(signal_name: str) -> str:
    if signal_name in ("COMPRA_FUERTE", "COMPRA"):
        return GREEN if signal_name == "COMPRA_FUERTE" else LIGHT_GREEN
    if signal_name in ("VENTA_FUERTE", "VENTA"):
        return RED
    return AMBER


def generate_top10_chart(report: ScanReport) -> io.BytesIO:
    """Genera un tablero visual PNG con el Top 10, precios, TP/SL y movimientos."""
    items = report.top10
    fig, ax = plt.subplots(figsize=(12, 7.2), dpi=140)
    fig.patch.set_facecolor(BG_COLOR)
    ax.set_facecolor(PANEL_COLOR)

    symbols = []
    scores = []
    colors = []

    for item in reversed(items):
        sig = item.signal
        if item.rank_delta is None and report.entered:
            tag = "NEW"
        elif item.rank_delta and item.rank_delta > 0:
            tag = f"+{item.rank_delta}"
        elif item.rank_delta and item.rank_delta < 0:
            tag = f"{item.rank_delta}"
        else:
            tag = "="
        symbols.append(f"#{item.rank} {sig.symbol} [{tag}]")
        # Desplazamos score de [-5, +5] a barra visible [1, 10]
        scores.append(sig.score + 5.5)
        colors.append(_signal_color(sig.signal))

    y_pos = range(len(symbols))
    bars = ax.barh(y_pos, scores, color=colors, height=0.62, alpha=0.9)

    ax.set_yticks(list(y_pos))
    ax.set_yticklabels(symbols, color=TEXT_COLOR, fontsize=10.5, fontweight="bold")
    ax.set_xlim(0, 15.5)
    ax.set_xticks([])
    for spine in ("top", "right", "bottom"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color("#334155")

    # Etiquetas de precio, señal, TP y SL a la derecha de cada barra
    for bar, item in zip(bars, reversed(items)):
        sig = item.signal
        label = (
            f"${sig.price:,.2f} ({sig.change_pct:+.1f}%)  |  {sig.signal.replace('_', ' ')}  "
            f"|  TP: ${sig.suggested_tp:,.2f}  |  SL: ${sig.suggested_sl:,.2f}"
        )
        ax.text(
            bar.get_width() + 0.25,
            bar.get_y() + bar.get_height() / 2,
            label,
            va="center",
            ha="left",
            color=TEXT_COLOR,
            fontsize=8.8,
        )

    now_str = datetime.now().strftime("%d/%m %H:%M")
    subtitle = "Señales técnicas automáticas (informativo, no garantiza resultados)"
    if report.entered or report.exited:
        ent = ", ".join(report.entered[:4]) if report.entered else "ninguno"
        ex = ", ".join(report.exited[:4]) if report.exited else "ninguno"
        subtitle = f"Entraron: {ent}   |   Salieron: {ex}"

    ax.set_title(
        f"TOP 10 ACTIVOS PARA TRADING — {now_str}\n{subtitle}",
        color=TEXT_COLOR,
        fontsize=12.5,
        fontweight="bold",
        loc="left",
        pad=14,
    )

    plt.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=BG_COLOR)
    plt.close(fig)
    buf.seek(0)
    return buf


def generate_asset_chart(sig: TechnicalSignal) -> io.BytesIO:
    """Genera gráfico de precio + SMA + TP/SL + RSI para un activo."""
    df = sig.history.tail(60).copy()
    close = df["Close"].astype(float)
    sma20 = close.rolling(20).mean()
    sma50 = close.rolling(50).mean()

    # Calcular serie RSI para el subpanel inferior
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, 1e-9)
    rsi_series = 100 - (100 / (1 + rs))

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(11, 6.8), dpi=140, gridspec_kw={"height_ratios": [3, 1]}, sharex=True
    )
    fig.patch.set_facecolor(BG_COLOR)
    for ax in (ax1, ax2):
        ax.set_facecolor(PANEL_COLOR)
        ax.tick_params(colors=MUTED_COLOR, labelsize=8.5)
        ax.grid(color="#334155", linestyle="--", linewidth=0.5, alpha=0.5)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.spines["left"].set_color("#334155")
        ax.spines["bottom"].set_color("#334155")

    # Panel superior: Precio + Medias + TP/SL
    ax1.plot(df.index, close, color=BLUE, linewidth=2.2, label="Precio")
    ax1.plot(df.index, sma20, color=AMBER, linewidth=1.2, linestyle="-", label="SMA 20")
    if not sma50.dropna().empty:
        ax1.plot(df.index, sma50, color="#c084fc", linewidth=1.2, linestyle="-", label="SMA 50")

    ax1.axhline(sig.suggested_tp, color=GREEN, linestyle="--", linewidth=1.5, label=f"Take Profit ${sig.suggested_tp:,.2f}")
    ax1.axhline(sig.suggested_sl, color=RED, linestyle="--", linewidth=1.5, label=f"Stop Loss ${sig.suggested_sl:,.2f}")

    ax1.set_title(
        f"{sig.symbol}  —  ${sig.price:,.2f} ({sig.change_pct:+.2f}%)  |  Señal: {sig.signal.replace('_', ' ')}",
        color=TEXT_COLOR,
        fontsize=12.5,
        fontweight="bold",
        loc="left",
        pad=10,
    )
    ax1.legend(loc="upper left", facecolor=BG_COLOR, edgecolor="#334155", labelcolor=TEXT_COLOR, fontsize=8.5)

    # Panel inferior: RSI
    ax2.plot(df.index, rsi_series, color="#38bdf8", linewidth=1.6)
    ax2.axhline(70, color=RED, linestyle=":", linewidth=1.0)
    ax2.axhline(30, color=GREEN, linestyle=":", linewidth=1.0)
    ax2.set_ylim(0, 100)
    ax2.set_ylabel("RSI (14)", color=MUTED_COLOR, fontsize=9)
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))

    plt.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=BG_COLOR)
    plt.close(fig)
    buf.seek(0)
    return buf
