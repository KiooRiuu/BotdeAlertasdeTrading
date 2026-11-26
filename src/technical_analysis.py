"""
Módulo de análisis técnico.
Calcula indicadores y genera señales (NO predicciones, señales probabilísticas).
"""

import logging
from dataclasses import dataclass
from typing import Optional

import pandas as pd
import ta
import yfinance as yf

logger = logging.getLogger(__name__)


@dataclass
class TechnicalSignal:
    symbol: str
    signal: str  # "COMPRA_FUERTE", "COMPRA", "NEUTRAL", "VENTA", "VENTA_FUERTE"
    rsi: float
    macd_signal: str  # "ALCISTA", "BAJISTA", "NEUTRAL"
    sma_trend: str  # "ARRIBA_SMA", "ABAJO_SMA"
    bollinger: str  # "SOBRECOMPRADO", "SOBREVENDIDO", "NORMAL"
    support: Optional[float] = None
    resistance: Optional[float] = None
    summary: str = ""


def _map_symbol_for_yfinance(symbol: str, asset_type: str) -> str:
    """Mapea símbolos al formato yfinance."""
    if asset_type == "crypto":
        # BTCUSDT -> BTC-USD
        base = symbol.replace("USDT", "").replace("BUSD", "")
        return f"{base}-USD"
    return symbol


def analyze(symbol: str, asset_type: str = "crypto", period: str = "3mo") -> Optional[TechnicalSignal]:
    """
    Analiza un activo con indicadores técnicos.
    Devuelve una señal basada en RSI, MACD, SMA, Bollinger Bands.
    """
    try:
        yf_symbol = _map_symbol_for_yfinance(symbol, asset_type)
        ticker = yf.Ticker(yf_symbol)
        df = ticker.history(period=period, interval="1d")

        if df.empty or len(df) < 30:
            logger.warning(f"Datos insuficientes para {symbol} ({len(df)} filas)")
            return None

        close = df["Close"]

        # === RSI (14 periodos) ===
        rsi_indicator = ta.momentum.RSIIndicator(close, window=14)
        rsi = rsi_indicator.rsi().iloc[-1]

        # === MACD ===
        macd_indicator = ta.trend.MACD(close)
        macd_line = macd_indicator.macd().iloc[-1]
        macd_signal_line = macd_indicator.macd_signal().iloc[-1]
        macd_hist = macd_indicator.macd_diff().iloc[-1]

        if macd_line > macd_signal_line and macd_hist > 0:
            macd_signal = "ALCISTA"
        elif macd_line < macd_signal_line and macd_hist < 0:
            macd_signal = "BAJISTA"
        else:
            macd_signal = "NEUTRAL"

        # === SMA 50 ===
        sma_50 = ta.trend.SMAIndicator(close, window=50).sma_indicator().iloc[-1]
        current_price = close.iloc[-1]
        sma_trend = "ARRIBA_SMA" if current_price > sma_50 else "ABAJO_SMA"

        # === Bollinger Bands ===
        bb = ta.volatility.BollingerBands(close, window=20, window_dev=2)
        bb_upper = bb.bollinger_hband().iloc[-1]
        bb_lower = bb.bollinger_lband().iloc[-1]

        if current_price >= bb_upper:
            bollinger = "SOBRECOMPRADO"
        elif current_price <= bb_lower:
            bollinger = "SOBREVENDIDO"
        else:
            bollinger = "NORMAL"

        # === Soporte y Resistencia (simplificado: mín/máx 20 días) ===
        recent = close.tail(20)
        support = float(recent.min())
        resistance = float(recent.max())

        # === Señal compuesta ===
        score = 0
        # RSI
        if rsi < 30:
            score += 2  # Sobrevendido = oportunidad de compra
        elif rsi < 45:
            score += 1
        elif rsi > 70:
            score -= 2  # Sobrecomprado = señal de venta
        elif rsi > 55:
            score -= 1

        # MACD
        if macd_signal == "ALCISTA":
            score += 1
        elif macd_signal == "BAJISTA":
            score -= 1

        # SMA
        if sma_trend == "ARRIBA_SMA":
            score += 1
        else:
            score -= 1

        # Bollinger
        if bollinger == "SOBREVENDIDO":
            score += 1
        elif bollinger == "SOBRECOMPRADO":
            score -= 1

        # Mapear score a señal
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

        # Resumen legible
        summary = (
            f"📊 {symbol}\n"
            f"  RSI: {rsi:.1f} {'⚠️ Sobrevendido' if rsi < 30 else '⚠️ Sobrecomprado' if rsi > 70 else '✅ Normal'}\n"
            f"  MACD: {macd_signal}\n"
            f"  Tendencia SMA50: {'📈 Alcista' if sma_trend == 'ARRIBA_SMA' else '📉 Bajista'}\n"
            f"  Bollinger: {bollinger}\n"
            f"  Soporte: ${support:,.2f} | Resistencia: ${resistance:,.2f}\n"
            f"  ➡️ Señal: {signal}"
        )

        return TechnicalSignal(
            symbol=symbol,
            signal=signal,
            rsi=rsi,
            macd_signal=macd_signal,
            sma_trend=sma_trend,
            bollinger=bollinger,
            support=support,
            resistance=resistance,
            summary=summary,
        )

    except Exception as e:
        logger.error(f"Error analizando {symbol}: {e}")
        return None
