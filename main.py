"""
Trading Alert Bot - Punto de entrada principal.
Uso: python main.py
"""

import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

# Cargar variables de entorno
load_dotenv()

# Configurar logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("bot.log", encoding="utf-8"),
    ],
)

logger = logging.getLogger(__name__)


def main():
    logger.info("=" * 50)
    logger.info("🤖 Iniciando Trading Alert Bot")
    logger.info("=" * 50)

    from src.telegram_bot import TradingBot

    bot = TradingBot()
    bot.run()


if __name__ == "__main__":
    main()
