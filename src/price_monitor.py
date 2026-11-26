"""
Módulo de monitoreo de precios en tiempo real.
Soporta: Crypto (Binance), Acciones (Yahoo Finance), Forex (Yahoo Finance).
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Optional

import yfinance as yf
from binance.client import Client as BinanceClient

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

    def get_crypto_price(self, symbol: str) -> Optional[PriceData]:
        """Obtiene precio de crypto via Binance."""
        try:
            if self._binance_client:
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
            else:
                # Fallback: usar yfinance para crypto
                return self._get_yfinance_price(f"{symbol[:3]}-USD", "crypto_yf")
        except Exception as e:
            logger.error(f"Error obteniendo precio crypto {symbol}: {e}")
            return None

    def get_stock_price(self, symbol: str) -> Optional[PriceData]:
        """Obtiene precio de acción via Yahoo Finance."""
        return self._get_yfinance_price(symbol, "yahoo_stock")

    def get_forex_price(self, symbol: str) -> Optional[PriceData]:
        """Obtiene precio de par de divisas via Yahoo Finance."""
        return self._get_yfinance_price(symbol, "yahoo_forex")

    def _get_yfinance_price(self, symbol: str, source: str) -> Optional[PriceData]:
        """Helper genérico para Yahoo Finance."""
        try:
            ticker = yf.Ticker(symbol)
            info = ticker.fast_info
            price = info.last_price
            if price is None or price <= 0:
                # Intentar con history
                hist = ticker.history(period="1d")
                if not hist.empty:
                    price = hist["Close"].iloc[-1]

            if price and price > 0:
                prev_close = getattr(info, "previous_close", None)
                change = None
                if prev_close and prev_close > 0:
                    change = ((price - prev_close) / prev_close) * 100

                return PriceData(
                    symbol=symbol,
                    price=float(price),
                    change_24h=change,
                    source=source,
                )
            return None
        except Exception as e:
            logger.error(f"Error yfinance {symbol}: {e}")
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
