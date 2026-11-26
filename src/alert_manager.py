"""
Gestor de alertas: carga configuración, evalúa umbrales, evita spam.
"""

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .price_monitor import PriceData

logger = logging.getLogger(__name__)

# No repetir la misma alerta en menos de 15 minutos
ALERT_COOLDOWN_SECONDS = 900


@dataclass
class AlertConfig:
    symbol: str
    asset_type: str  # crypto, stock, forex
    take_profit: float
    stop_loss: float
    enabled: bool = True
    note: str = ""


@dataclass
class TriggeredAlert:
    config: AlertConfig
    price_data: PriceData
    trigger_type: str  # "TAKE_PROFIT" o "STOP_LOSS"
    message: str = ""


class AlertManager:
    def __init__(self, config_path: str = "config/alerts.json"):
        self.config_path = Path(config_path)
        self.alerts: list[AlertConfig] = []
        self._last_triggered: dict[str, float] = {}  # symbol -> timestamp
        self.load_config()

    def load_config(self):
        """Carga alertas desde el archivo JSON."""
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            self.alerts = [
                AlertConfig(
                    symbol=a["symbol"],
                    asset_type=a["type"],
                    take_profit=a["take_profit"],
                    stop_loss=a["stop_loss"],
                    enabled=a.get("enabled", True),
                    note=a.get("note", ""),
                )
                for a in data.get("alerts", [])
            ]
            logger.info(f"Cargadas {len(self.alerts)} alertas ({sum(1 for a in self.alerts if a.enabled)} activas)")
        except FileNotFoundError:
            logger.error(f"Archivo de alertas no encontrado: {self.config_path}")
            self.alerts = []
        except json.JSONDecodeError as e:
            logger.error(f"Error parseando alertas: {e}")
            self.alerts = []

    def save_config(self):
        """Guarda la configuración actual al archivo JSON."""
        data = {
            "alerts": [
                {
                    "symbol": a.symbol,
                    "type": a.asset_type,
                    "take_profit": a.take_profit,
                    "stop_loss": a.stop_loss,
                    "enabled": a.enabled,
                    "note": a.note,
                }
                for a in self.alerts
            ]
        }
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def add_alert(self, symbol: str, asset_type: str, take_profit: float, stop_loss: float, note: str = "") -> AlertConfig:
        """Agrega una nueva alerta."""
        alert = AlertConfig(
            symbol=symbol,
            asset_type=asset_type,
            take_profit=take_profit,
            stop_loss=stop_loss,
            note=note,
        )
        self.alerts.append(alert)
        self.save_config()
        return alert

    def remove_alert(self, symbol: str) -> bool:
        """Elimina una alerta por símbolo."""
        before = len(self.alerts)
        self.alerts = [a for a in self.alerts if a.symbol != symbol]
        if len(self.alerts) < before:
            self.save_config()
            return True
        return False

    def check_price(self, alert: AlertConfig, price_data: PriceData) -> Optional[TriggeredAlert]:
        """Evalúa si un precio dispara una alerta."""
        if not alert.enabled:
            return None

        # Anti-spam: no repetir alertas
        last = self._last_triggered.get(alert.symbol, 0)
        if time.time() - last < ALERT_COOLDOWN_SECONDS:
            return None

        price = price_data.price
        triggered = None

        if price >= alert.take_profit:
            triggered = TriggeredAlert(
                config=alert,
                price_data=price_data,
                trigger_type="TAKE_PROFIT",
                message=(
                    f"🟢 ¡TAKE PROFIT ALCANZADO!\n\n"
                    f"💰 {alert.symbol}\n"
                    f"📈 Precio actual: ${price:,.4f}\n"
                    f"🎯 Tu objetivo era: ${alert.take_profit:,.4f}\n"
                    f"{'📝 ' + alert.note if alert.note else ''}\n\n"
                    f"⚡ ACCIÓN SUGERIDA: Considerar vender para asegurar ganancias"
                ),
            )
        elif price <= alert.stop_loss:
            triggered = TriggeredAlert(
                config=alert,
                price_data=price_data,
                trigger_type="STOP_LOSS",
                message=(
                    f"🔴 ¡STOP LOSS ALCANZADO!\n\n"
                    f"💰 {alert.symbol}\n"
                    f"📉 Precio actual: ${price:,.4f}\n"
                    f"🛑 Tu stop-loss era: ${alert.stop_loss:,.4f}\n"
                    f"{'📝 ' + alert.note if alert.note else ''}\n\n"
                    f"⚡ ACCIÓN SUGERIDA: Considerar vender para limitar pérdidas"
                ),
            )

        if triggered:
            self._last_triggered[alert.symbol] = time.time()

        return triggered

    def get_active_alerts(self) -> list[AlertConfig]:
        """Retorna alertas activas."""
        return [a for a in self.alerts if a.enabled]
