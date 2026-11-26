"""
Cliente directo y liviano para Yahoo Finance (Chart + Search API).
Evita fallos de cookies/crumb de versiones antiguas de yfinance en servidores en la nube.
"""

import json
import logging
import urllib.parse
import urllib.request
from typing import Optional

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}


def _http_get_json(url: str, timeout: int = 10) -> Optional[dict]:
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def map_crypto_to_yahoo(symbol: str) -> str:
    """Convierte BTCUSDT / DOGEUSDT / BTC-USD al formato de Yahoo Finance."""
    sym = symbol.upper().strip()
    if "-" in sym:
        return sym
    for quote in ("USDT", "BUSD", "USDC"):
        if sym.endswith(quote) and len(sym) > len(quote):
            return f"{sym[:-len(quote)]}-USD"
    return f"{sym}-USD"


def fetch_yahoo_chart(symbol: str, range_str: str = "5d", interval: str = "1d") -> Optional[dict]:
    """Obtiene datos de gráfico y precio actual desde Yahoo Finance v8."""
    encoded = urllib.parse.quote(symbol.strip())
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        url = f"https://{host}/v8/finance/chart/{encoded}?range={range_str}&interval={interval}"
        try:
            data = _http_get_json(url)
            results = (data or {}).get("chart", {}).get("result")
            if results:
                return results[0]
        except Exception as e:
            logger.debug(f"Yahoo chart fallo ({host}) para {symbol}: {e}")
    return None


def search_yahoo_symbol(query: str) -> Optional[tuple[str, str]]:
    """
    Busca un ticker por nombre o símbolo (ej. 'Coca Cola' -> ('KO', 'stock')).
    Retorna (symbol, asset_type) o None.
    """
    encoded = urllib.parse.quote(query.strip())
    url = f"https://query1.finance.yahoo.com/v1/finance/search?q={encoded}&quotesCount=6&newsCount=0"
    try:
        data = _http_get_json(url)
        quotes = (data or {}).get("quotes", [])
        type_map = {
            "EQUITY": "stock",
            "ETF": "stock",
            "INDEX": "stock",
            "CRYPTOCURRENCY": "crypto",
            "CURRENCY": "forex",
        }
        for q in quotes:
            qtype = q.get("quoteType", "")
            sym = q.get("symbol")
            if sym and qtype in type_map:
                return sym, type_map[qtype]
        if quotes and quotes[0].get("symbol"):
            return quotes[0]["symbol"], "stock"
    except Exception as e:
        logger.debug(f"Yahoo search fallo para '{query}': {e}")
    return None
