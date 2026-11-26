"""
Escáner automático de mercado: evalúa acciones y criptomonedas, genera el Top 10
y compara cambios respecto al reporte anterior (entradas, salidas, subidas, bajadas).
"""

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .technical_analysis import TechnicalSignal, analyze

logger = logging.getLogger(__name__)

# Universo de activos líquidos para escanear automáticamente
MARKET_UNIVERSE: list[tuple[str, str]] = [
    ("AAPL", "stock"),
    ("MSFT", "stock"),
    ("NVDA", "stock"),
    ("TSLA", "stock"),
    ("AMZN", "stock"),
    ("META", "stock"),
    ("GOOGL", "stock"),
    ("AMD", "stock"),
    ("NFLX", "stock"),
    ("KO", "stock"),
    ("PEP", "stock"),
    ("JPM", "stock"),
    ("V", "stock"),
    ("WMT", "stock"),
    ("DIS", "stock"),
    ("PLTR", "stock"),
    ("PYPL", "stock"),
    ("COST", "stock"),
    ("XOM", "stock"),
    ("BAC", "stock"),
    ("BTCUSDT", "crypto"),
    ("ETHUSDT", "crypto"),
    ("SOLUSDT", "crypto"),
    ("BNBUSDT", "crypto"),
    ("XRPUSDT", "crypto"),
]


@dataclass
class RankedAsset:
    rank: int
    signal: TechnicalSignal
    rank_delta: Optional[int] = None  # +2 subió 2 puestos, -1 bajó 1, None = nuevo en Top 10
    prev_price: Optional[float] = None
    price_diff_pct: Optional[float] = None


@dataclass
class ScanReport:
    top10: list[RankedAsset]
    entered: list[str] = field(default_factory=list)
    exited: list[str] = field(default_factory=list)
    all_signals: list[TechnicalSignal] = field(default_factory=list)
    strong_alerts: list[TechnicalSignal] = field(default_factory=list)


class MarketScanner:
    def __init__(self, state_path: str = "config/top10_state.json"):
        self.state_path = Path(state_path)
        self._previous_state: dict = self._load_state()

    def _load_state(self) -> dict:
        try:
            if self.state_path.exists():
                with open(self.state_path, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception as e:
            logger.warning(f"No se pudo leer estado previo del Top 10: {e}")
        return {"top10": [], "prices": {}}

    def _save_state(self, top10: list[RankedAsset]):
        data = {
            "top10": [item.signal.symbol for item in top10],
            "prices": {item.signal.symbol: item.signal.price for item in top10},
        }
        self._previous_state = data
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.state_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            logger.warning(f"No se pudo guardar estado del Top 10: {e}")

    @staticmethod
    def _opportunity_sort_key(sig: TechnicalSignal) -> tuple:
        """
        Ordena activos priorizando señales claras de compra/trading activo y buen momentum.
        """
        return (sig.score, abs(sig.change_pct), -abs(sig.rsi - 50))

    def scan_market(self, top_n: int = 10) -> ScanReport:
        """Escanea todo el universo en paralelo y construye el Top 10 con variaciones."""
        signals: list[TechnicalSignal] = []

        with ThreadPoolExecutor(max_workers=6) as executor:
            futures = {
                executor.submit(analyze, sym, atype): sym
                for sym, atype in MARKET_UNIVERSE
            }
            for future in as_completed(futures):
                try:
                    sig = future.result()
                    if sig:
                        signals.append(sig)
                except Exception as e:
                    logger.debug(f"Error escaneando {futures[future]}: {e}")

        # Ordenar de mejor score técnico hacia abajo
        signals.sort(key=self._opportunity_sort_key, reverse=True)
        top_signals = signals[:top_n]

        prev_list: list[str] = self._previous_state.get("top10", [])
        prev_prices: dict[str, float] = self._previous_state.get("prices", {})
        prev_rank_map = {sym: idx + 1 for idx, sym in enumerate(prev_list)}

        ranked: list[RankedAsset] = []
        current_symbols = []
        for idx, sig in enumerate(top_signals, start=1):
            sym = sig.symbol
            current_symbols.append(sym)
            rank_delta = (prev_rank_map[sym] - idx) if sym in prev_rank_map else None
            prev_p = prev_prices.get(sym)
            diff_pct = ((sig.price - prev_p) / prev_p * 100) if prev_p and prev_p > 0 else None
            ranked.append(
                RankedAsset(
                    rank=idx,
                    signal=sig,
                    rank_delta=rank_delta,
                    prev_price=prev_p,
                    price_diff_pct=diff_pct,
                )
            )

        entered = [s for s in current_symbols if s not in prev_list] if prev_list else []
        exited = [s for s in prev_list if s not in current_symbols] if prev_list else []
        strong_alerts = [s for s in signals if s.signal in ("COMPRA_FUERTE", "VENTA_FUERTE")]

        self._save_state(ranked)

        return ScanReport(
            top10=ranked,
            entered=entered,
            exited=exited,
            all_signals=signals,
            strong_alerts=strong_alerts,
        )
