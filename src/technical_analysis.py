"""
Módulo de análisis técnico.
Calcula indicadores, niveles sugeridos de Take Profit / Stop Loss y retorna serie histórica.
"""

import logging
from dataclasses import dataclass
from typing import Optional

import pandas as pd
import ta
import yfinance as yf

from .yahoo_client import fetch_yahoo_chart, map_crypto_to_yahoo

logger = logging.getLogger(__name__)


@dataclass
class TechnicalSignal:
    symbol: str
    asset_type: str
    price: float
    change_pct: float
    signal: str  # "COMPRA_FUERTE", "COMPRA", "NEUTRAL", "VENTA", "VENTA_FUERTE"
    score: int
    rsi: float
    macd_signal: str  # "ALCISTA", "BAJISTA", "NEUTRAL"
    sma_trend: str  # "ARRIBA_SMA", "ABAJO_SMA"
    bollinger: str  # "SOBRECOMPRADO", "SOBREVENDIDO", "NORMAL"
    support: float
    resistance: float
    suggested_tp: float
    suggested_sl: float
    atr: float
    history: Optional[pd.DataFrame] = None
    summary: str = ""


def _map_symbol_for_yfinance(symbol: str, asset_type: str) -> str:
    """Mapea símbolos al formato yfinance."""
    if asset_type == "crypto":
        return map_crypto_to_yahoo(symbol)
    return symbol


def _build_ohlc_dataframe(symbol: str, asset_type: str, period: str = "6mo") -> Optional[pd.DataFrame]:
    """Construye un DataFrame OHLC limpio desde Yahoo Chart API (o yfinance respaldo)."""
    yf_symbol = _map_symbol_for_yfinance(symbol, asset_type)
    chart = fetch_yahoo_chart(yf_symbol, range_str=period, interval="1d")
    if chart:
        timestamps = chart.get("timestamp", [])
        quote = chart.get("indicators", {}).get("quote", [{}])[0]
        highs = quote.get("high", [])
        lows = quote.get("low", [])
        closes = quote.get("close", [])
        if timestamps and closes and len(closes) == len(timestamps):
            df = pd.DataFrame({
                "Date": pd.to_datetime(timestamps, unit="s"),
                "High": highs,
                "Low": lows,
                "Close": closes,
            }).dropna()
            if len(df) >= 30:
                df = df.set_index("Date")
                return df

    try:
        ticker = yf.Ticker(yf_symbol)
        hist = ticker.history(period=period, interval="1d")
        if not hist.empty and len(hist) >= 30:
            return hist[["High", "Low", "Close"]].dropna()
    except Exception as e:
        logger.debug(f"yfinance respaldo falló en {symbol}: {e}")
    return None


def analyze(symbol: str, asset_type: str = "stock", period: str = "6mo") -> Optional[TechnicalSignal]:
    """
    Analiza un activo con indicadores técnicos y calcula niveles sugeridos de TP / SL.
    """
    try:
        df = _build_ohlc_dataframe(symbol, asset_type, period=period)
        if df is None or len(df) < 30:
            logger.warning(f"Datos insuficientes para {symbol}")
            return None

        close = df["Close"].astype(float)
        high = df["High"].astype(float)
        low = df["Low"].astype(float)

        current_price = float(close.iloc[-1])
        prev_price = float(close.iloc[-2]) if len(close) >= 2 else current_price
        change_pct = ((current_price - prev_price) / prev_price * 100) if prev_price > 0 else 0.0

        # === RSI (14 periodos) ===
        rsi = float(ta.momentum.RSIIndicator(close, window=14).rsi().iloc[-1])

        # === MACD ===
        macd_indicator = ta.trend.MACD(close)
        macd_line = float(macd_indicator.macd().iloc[-1])
        macd_signal_line = float(macd_indicator.macd_signal().iloc[-1])
        macd_hist = float(macd_indicator.macd_diff().iloc[-1])

        if macd_line > macd_signal_line and macd_hist > 0:
            macd_signal = "ALCISTA"
        elif macd_line < macd_signal_line and macd_hist < 0:
            macd_signal = "BAJISTA"
        else:
            macd_signal = "NEUTRAL"

        # === SMA 50 (o SMA 20 si hay menos velas) ===
        sma_window = 50 if len(close) >= 50 else 20
        sma_val = float(ta.trend.SMAIndicator(close, window=sma_window).sma_indicator().iloc[-1])
        sma_trend = "ARRIBA_SMA" if current_price > sma_val else "ABAJO_SMA"

        # === Bollinger Bands ===
        bb = ta.volatility.BollingerBands(close, window=20, window_dev=2)
        bb_upper = float(bb.bollinger_hband().iloc[-1])
        bb_lower = float(bb.bollinger_lband().iloc[-1])
        if current_price >= bb_upper:
            bollinger = "SOBRECOMPRADO"
        elif current_price <= bb_lower:
            bollinger = "SOBREVENDIDO"
        else:
            bollinger = "NORMAL"

        # === Soporte, Resistencia y ATR (volatilidad) ===
        recent = close.tail(20)
        support = float(recent.min())
        resistance = float(recent.max())
        atr = float(ta.volatility.AverageTrueRange(high, low, close, window=14).average_true_range().iloc[-1])
        if pd.isna(atr) or atr <= 0:
            atr = current_price * 0.02

        # === Score compuesto ===
        score = 0
        if rsi < 30:
            score += 2
        elif rsi < 45:
            score += 1
        elif rsi > 70:
            score -= 2
        elif rsi > 55:
            score -= 1

        if macd_signal == "ALCISTA":
            score += 1
        elif macd_signal == "BAJISTA":
            score -= 1

        if sma_trend == "ARRIBA_SMA":
            score += 1
        else:
            score -= 1

        if bollinger == "SOBREVENDIDO":
            score += 1
        elif bollinger == "SOBRECOMPRADO":
            score -= 1

        if score >= 3:
            signal = "COMPRA_FUERTE"
        elif score >= 1:
            signal = "COMPRA"
        elif score <= -3:
            signal = "VENTA_FUERTE"
        elif score <= -1:
            signal = "VENTA"
        else:
            signal = "NEUTRAL"

        # === Niveles sugeridos (TP / SL basados en ATR + soporte/resistencia) ===
        if score >= 0:
            suggested_tp = max(resistance, current_price + 2.2 * atr)
            suggested_sl = min(current_price - 1.5 * atr, max(support * 0.99, current_price - 2.5 * atr))
            if suggested_sl <= 0 or suggested_sl >= current_price:
                suggested_sl = current_price * 0.96
            if suggested_tp <= current_price:
                suggested_tp = current_price * 1.06
        else:
            # Si está bajista: TP = zona de rebote/resistencia para vender, SL = piso crítico
            suggested_tp = current_price + 1.2 * atr
            suggested_sl = max(current_price - 1.5 * atr, current_price * 0.92)

        suggested_tp = round(suggested_tp, 4)
        suggested_sl = round(suggested_sl, 4)

        action_hint = {
            "COMPRA_FUERTE": "🟢 OPORTUNIDAD DE COMPRA FUERTE",
            "COMPRA": "🟢 TENDENCIA ALCISTA (COMPRA)",
            "NEUTRAL": "🟡 ESPERAR CONFIRMACIÓN",
            "VENTA": "🔴 PRECAUCIÓN / CONSIDERAR VENTA",
            "VENTA_FUERTE": "🔴 SEÑAL DE VENTA FUERTE",
        }[signal]

        summary = (
            f"📊 {symbol} (${current_price:,.2f} | {change_pct:+.2f}%)\n"
            f"  RSI: {rsi:.1f} {'⚠️ Sobrevendido' if rsi < 30 else '⚠️ Sobrecomprado' if rsi > 70 else '✅ Normal'}\n"
            f"  MACD: {macd_signal} | SMA{sma_window}: {'📈 Alcista' if sma_trend == 'ARRIBA_SMA' else '📉 Bajista'}\n"
            f"  Bollinger: {bollinger}\n"
            f"  Soporte: ${support:,.2f} | Resistencia: ${resistance:,.2f}\n"
            f"  🎯 TP sugerido: ${suggested_tp:,.2f} | 🛑 SL sugerido: ${suggested_sl:,.2f}\n"
            f"  ➡️ {action_hint}"
        )

        return TechnicalSignal(
            symbol=symbol,
            asset_type=asset_type,
            price=current_price,
            change_pct=change_pct,
            signal=signal,
            score=score,
            rsi=rsi,
            macd_signal=macd_signal,
            sma_trend=sma_trend,
            bollinger=bollinger,
            support=support,
            resistance=resistance,
            suggested_tp=suggested_tp,
            suggested_sl=suggested_sl,
            atr=atr,
            history=df,
            summary=summary,
        )

    except Exception as e:
        logger.error(f"Error analizando {symbol}: {e}")
        return None
