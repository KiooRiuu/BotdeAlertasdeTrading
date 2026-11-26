"""
Módulo de monitoreo de precios en tiempo real.
Soporta: Crypto (Binance + Yahoo Finance), Acciones (Yahoo Finance), Forex (Yahoo Finance).
"""

import logging
from dataclasses import dataclass
from typing import Optional

import yfinance as yf
from binance.client import Client as BinanceClient

from .yahoo_client import fetch_yahoo_chart, map_crypto_to_yahoo, search_yahoo_symbol

logger = logging.getLogger(__name__)


@dataclass
class PriceData:
    symbol: str
    price: float
    change_24h: Optional[float] = None
    high_24h: Optional[float] = None
    low_24h: Optional[float] = None
    volume: Optional[float] = None
    source: str = "unknown"


class PriceMonitor:
    """Obtiene precios de múltiples fuentes."""

    def __init__(self, binance_api_key: str = "", binance_api_secret: str = ""):
        self._binance_client = None
        if binance_api_key and binance_api_secret:
            try:
                self._binance_client = BinanceClient(binance_api_key, binance_api_secret)
                logger.info("Binance client inicializado correctamente")
            except Exception as e:
                logger.warning(f"No se pudo conectar a Binance: {e}")

    def resolve_symbol(self, user_input: str) -> tuple[str, str]:
        """
        Resuelve un símbolo o nombre de empresa (ej. 'KO', 'Coca Cola', 'BTCUSDT').
        Retorna (symbol, asset_type).
        """
        raw = user_input.strip()
        upper = raw.upper()

        if " " not in raw:
            if upper.endswith(("USDT", "BUSD", "USDC")) or "-USD" in upper:
                return upper, "crypto"
            if "=" in upper:
                return upper, "forex"
            if fetch_yahoo_chart(upper, range_str="5d"):
                return upper, "stock"

        found = search_yahoo_symbol(raw)
        if found:
            return found
        return upper, "stock"

    def get_crypto_price(self, symbol: str) -> Optional[PriceData]:
        """Obtiene precio de crypto via Binance (si está disponible) o Yahoo Finance."""
        if self._binance_client and not symbol.endswith("-USD"):
            try:
                ticker = self._binance_client.get_ticker(symbol=symbol)
                return PriceData(
                    symbol=symbol,
                    price=float(ticker["lastPrice"]),
                    change_24h=float(ticker["priceChangePercent"]),
                    high_24h=float(ticker["highPrice"]),
                    low_24h=float(ticker["lowPrice"]),
                    volume=float(ticker["volume"]),
                    source="binance",
                )
            except Exception as e:
                logger.warning(f"Binance falló para {symbol}, usando Yahoo Finance: {e}")

        yf_sym = map_crypto_to_yahoo(symbol)
        data = self._get_yfinance_price(yf_sym, "yahoo_crypto")
        if data:
            data.symbol = symbol
        return data

    def get_stock_price(self, symbol: str) -> Optional[PriceData]:
        """Obtiene precio de acción via Yahoo Finance."""
        return self._get_yfinance_price(symbol, "yahoo_stock")

    def get_forex_price(self, symbol: str) -> Optional[PriceData]:
        """Obtiene precio de par de divisas via Yahoo Finance."""
        return self._get_yfinance_price(symbol, "yahoo_forex")

    def _get_yfinance_price(self, symbol: str, source: str) -> Optional[PriceData]:
        """Obtiene precio vía Yahoo Chart API directa y usa yfinance como respaldo."""
        chart = fetch_yahoo_chart(symbol, range_str="5d", interval="1d")
        if chart:
            meta = chart.get("meta", {})
            price = meta.get("regularMarketPrice")
            closes = [
                c for c in chart.get("indicators", {}).get("quote", [{}])[0].get("close", [])
                if c is not None
            ]
            if (price is None or price <= 0) and closes:
                price = closes[-1]

            if price and price > 0:
                change = meta.get("regularMarketChangePercent")
                if change is None:
                    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
                    if prev and prev > 0:
                        change = ((float(price) - float(prev)) / float(prev)) * 100

                return PriceData(
                    symbol=symbol,
                    price=float(price),
                    change_24h=float(change) if change is not None else None,
                    high_24h=float(meta["regularMarketDayHigh"]) if meta.get("regularMarketDayHigh") else None,
                    low_24h=float(meta["regularMarketDayLow"]) if meta.get("regularMarketDayLow") else None,
                    source=source,
                )

        # Respaldo con librería yfinance
        try:
            ticker = yf.Ticker(symbol)
            hist = ticker.history(period="5d")
            if not hist.empty:
                price = float(hist["Close"].iloc[-1])
                change = None
                if len(hist) >= 2 and hist["Close"].iloc[-2] > 0:
                    prev = float(hist["Close"].iloc[-2])
                    change = ((price - prev) / prev) * 100
                return PriceData(symbol=symbol, price=price, change_24h=change, source=source)
        except Exception as e:
            logger.error(f"Error yfinance respaldo {symbol}: {e}")

        return None

    def get_price(self, symbol: str, asset_type: str) -> Optional[PriceData]:
        """Obtiene precio según el tipo de activo."""
        handlers = {
            "crypto": self.get_crypto_price,
            "stock": self.get_stock_price,
            "forex": self.get_forex_price,
        }
        handler = handlers.get(asset_type)
        if handler:
            return handler(symbol)
        logger.error(f"Tipo de activo desconocido: {asset_type}")
        return None
