"""
Bot de Telegram para alertas de trading.
Comandos disponibles:
  /start        - Bienvenida y ayuda
  /precio BTC   - Ver precio actual
  /alertas      - Listar alertas activas
  /agregar      - Agregar nueva alerta
  /eliminar SYM - Eliminar alerta
  /analisis BTC - Análisis técnico completo
  /resumen      - Resumen de todos los activos monitoreados
"""

import logging
import os

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    CallbackQueryHandler,
    ConversationHandler,
    MessageHandler,
    filters,
)

from . import technical_analysis as ta_module
from .alert_manager import AlertManager
from .price_monitor import PriceMonitor

logger = logging.getLogger(__name__)

# Estados para conversación de agregar alerta
SYMBOL, ASSET_TYPE, TAKE_PROFIT, STOP_LOSS = range(4)


class TradingBot:
    def __init__(self):
        self.token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        raw_chat_ids = os.getenv("TELEGRAM_CHAT_ID", "")
        self.authorized_chat_ids = [cid.strip() for cid in raw_chat_ids.split(",") if cid.strip()]
        self.price_monitor = PriceMonitor(
            binance_api_key=os.getenv("BINANCE_API_KEY", ""),
            binance_api_secret=os.getenv("BINANCE_API_SECRET", ""),
        )
        self.alert_manager = AlertManager()
        self.app: Application = None

    def _is_authorized(self, update: Update) -> bool:
        """Solo responde a los chats o grupos autorizados."""
        chat_id = str(update.effective_chat.id)
        if self.authorized_chat_ids and chat_id not in self.authorized_chat_ids:
            logger.warning(f"Acceso no autorizado desde chat_id: {chat_id}")
            return False
        return True

    @staticmethod
    def _detect_asset_type(symbol: str) -> str:
        """Infiere el tipo de activo a partir del símbolo."""
        if symbol.endswith("USDT") or symbol.endswith("BUSD"):
            return "crypto"
        if "=" in symbol:
            return "forex"
        return "stock"

    # ============================================================
    # COMANDOS
    # ============================================================

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Mensaje de bienvenida."""
        if not self._is_authorized(update):
            await update.message.reply_text("⛔ No autorizado.")
            return

        await update.message.reply_text(
            "🤖 *Bot de Alertas de Trading*\n\n"
            "Comandos disponibles:\n\n"
            "📊 */precio* `BTCUSDT` — Ver precio actual\n"
            "🔔 */alertas* — Ver alertas activas\n"
            "➕ */agregar* — Crear nueva alerta\n"
            "❌ */eliminar* `BTCUSDT` — Eliminar alerta\n"
            "📈 */analisis* `BTCUSDT` — Análisis técnico\n"
            "📋 */resumen* — Resumen de mercado\n"
            "🆔 */miid* — Ver tu Chat ID\n\n"
            "⚠️ *DISCLAIMER*: Este bot NO da consejos financieros.\n"
            "Las señales son indicadores técnicos, NO predicciones.",
            parse_mode="Markdown",
        )

    async def cmd_my_id(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Muestra el chat ID del usuario o grupo actual (útil para configurar)."""
        chat_type = update.effective_chat.type
        label = "del grupo" if chat_type in ("group", "supergroup") else "de este chat"
        await update.message.reply_text(
            f"🆔 El Chat ID {label} es: `{update.effective_chat.id}`",
            parse_mode="Markdown",
        )

    async def cmd_price(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Muestra el precio actual de un activo."""
        if not self._is_authorized(update):
            return

        if not context.args:
            await update.message.reply_text("Uso: /precio BTCUSDT (crypto) o /precio AAPL (acción)")
            return

        symbol = context.args[0].upper()
        asset_type = self._detect_asset_type(symbol)

        msg = await update.message.reply_text(f"⏳ Obteniendo precio de {symbol}...")
        price_data = self.price_monitor.get_price(symbol, asset_type)

        if price_data:
            change_str = ""
            if price_data.change_24h is not None:
                emoji = "📈" if price_data.change_24h >= 0 else "📉"
                change_str = f"\n{emoji} Cambio 24h: {price_data.change_24h:+.2f}%"

            extra = ""
            if price_data.high_24h:
                extra += f"\n🔺 Máximo 24h: ${price_data.high_24h:,.4f}"
            if price_data.low_24h:
                extra += f"\n🔻 Mínimo 24h: ${price_data.low_24h:,.4f}"

            await msg.edit_text(
                f"💰 *{symbol}*\n\n"
                f"💵 Precio: ${price_data.price:,.4f}"
                f"{change_str}{extra}\n"
                f"📡 Fuente: {price_data.source}",
                parse_mode="Markdown",
            )
        else:
            await msg.edit_text(f"❌ No se pudo obtener el precio de {symbol}")

    async def cmd_alerts(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Lista alertas activas."""
        if not self._is_authorized(update):
            return

        active = self.alert_manager.get_active_alerts()
        if not active:
            await update.message.reply_text("📭 No hay alertas activas.\nUsa /agregar para crear una.")
            return

        lines = ["🔔 *Alertas Activas:*\n"]
        for a in active:
            emoji = {"crypto": "🪙", "stock": "📊", "forex": "💱"}.get(a.asset_type, "📌")
            lines.append(
                f"{emoji} *{a.symbol}*\n"
                f"  🟢 Take Profit: ${a.take_profit:,.4f}\n"
                f"  🔴 Stop Loss: ${a.stop_loss:,.4f}\n"
                f"  {'📝 ' + a.note if a.note else ''}\n"
            )

        await update.message.reply_text("\n".join(lines), parse_mode="Markdown")

    async def cmd_add_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Inicia el flujo para agregar una alerta (o crea en 1 línea si pasan args)."""
        if not self._is_authorized(update):
            return ConversationHandler.END

        # Modo rápido ideal para grupos: /agregar BTCUSDT 105000 95000
        if len(context.args) >= 3:
            symbol = context.args[0].upper().strip()
            try:
                tp = float(context.args[1].replace(",", "").strip())
                sl = float(context.args[2].replace(",", "").strip())
            except ValueError:
                await update.message.reply_text("❌ Formato inválido. Ejemplo: `/agregar BTCUSDT 105000 95000`", parse_mode="Markdown")
                return ConversationHandler.END

            asset_type = self._detect_asset_type(symbol)
            alert = self.alert_manager.add_alert(
                symbol=symbol,
                asset_type=asset_type,
                take_profit=tp,
                stop_loss=sl,
            )
            await update.message.reply_text(
                f"✅ *Alerta creada:*\n\n"
                f"📌 {alert.symbol} ({alert.asset_type})\n"
                f"🟢 Take Profit: ${alert.take_profit:,.4f}\n"
                f"🔴 Stop Loss: ${alert.stop_loss:,.4f}",
                parse_mode="Markdown",
            )
            return ConversationHandler.END

        context.user_data["new_alert"] = {}
        await update.message.reply_text(
            "➕ *Agregar nueva alerta*\n\n"
            "Modo rápido: `/agregar BTCUSDT 105000 95000`\n\n"
            "O responde con el símbolo del activo:\n"
            "• Crypto: `BTCUSDT`, `ETHUSDT`\n"
            "• Acción: `AAPL`, `TSLA`\n"
            "• Forex: `EURUSD=X`",
            parse_mode="Markdown",
        )
        return SYMBOL

    async def cmd_add_symbol(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Recibe el símbolo."""
        alert_data = context.user_data.setdefault("new_alert", {})
        alert_data["symbol"] = update.message.text.upper().strip()
        keyboard = [
            [
                InlineKeyboardButton("🪙 Crypto", callback_data="type_crypto"),
                InlineKeyboardButton("📊 Acción", callback_data="type_stock"),
                InlineKeyboardButton("💱 Forex", callback_data="type_forex"),
            ]
        ]
        await update.message.reply_text(
            f"Símbolo: *{alert_data['symbol']}*\n\n¿Qué tipo de activo es?",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )
        return ASSET_TYPE

    async def cmd_add_type(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Recibe el tipo de activo."""
        query = update.callback_query
        await query.answer()
        asset_type = query.data.replace("type_", "")
        alert_data = context.user_data.setdefault("new_alert", {})
        alert_data["asset_type"] = asset_type
        await query.edit_message_text(f"Tipo: *{asset_type}*\n\n💰 Escribe el precio de *Take Profit* (venta arriba):", parse_mode="Markdown")
        return TAKE_PROFIT

    async def cmd_add_tp(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Recibe take profit."""
        try:
            tp = float(update.message.text.replace(",", "").strip())
            alert_data = context.user_data.setdefault("new_alert", {})
            alert_data["take_profit"] = tp
            await update.message.reply_text(f"🟢 Take Profit: ${tp:,.4f}\n\n🛑 Ahora escribe el precio de *Stop Loss* (venta abajo):", parse_mode="Markdown")
            return STOP_LOSS
        except ValueError:
            await update.message.reply_text("❌ Número inválido. Escribe solo el precio (ej: 105000.50):")
            return TAKE_PROFIT

    async def cmd_add_sl(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Recibe stop loss y guarda la alerta."""
        try:
            sl = float(update.message.text.replace(",", "").strip())
            data = context.user_data.pop("new_alert", {})
            alert = self.alert_manager.add_alert(
                symbol=data["symbol"],
                asset_type=data["asset_type"],
                take_profit=data["take_profit"],
                stop_loss=sl,
            )
            await update.message.reply_text(
                f"✅ *Alerta creada:*\n\n"
                f"📌 {alert.symbol} ({alert.asset_type})\n"
                f"🟢 Take Profit: ${alert.take_profit:,.4f}\n"
                f"🔴 Stop Loss: ${sl:,.4f}\n\n"
                f"El bot te avisará cuando el precio cruce estos niveles.",
                parse_mode="Markdown",
            )
            return ConversationHandler.END
        except ValueError:
            await update.message.reply_text("❌ Número inválido. Escribe solo el precio:")
            return STOP_LOSS

    async def cmd_add_cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Cancela el flujo de agregar."""
        await update.message.reply_text("❌ Operación cancelada.")
        return ConversationHandler.END

    async def cmd_remove(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Elimina una alerta."""
        if not self._is_authorized(update):
            return

        if not context.args:
            await update.message.reply_text("Uso: /eliminar BTCUSDT")
            return

        symbol = context.args[0].upper()
        if self.alert_manager.remove_alert(symbol):
            await update.message.reply_text(f"✅ Alerta para {symbol} eliminada.")
        else:
            await update.message.reply_text(f"❌ No se encontró alerta para {symbol}.")

    async def cmd_analysis(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Análisis técnico de un activo."""
        if not self._is_authorized(update):
            return

        if not context.args:
            await update.message.reply_text("Uso: /analisis BTCUSDT")
            return

        symbol = context.args[0].upper()
        asset_type = self._detect_asset_type(symbol)

        msg = await update.message.reply_text(f"⏳ Analizando {symbol}...")
        signal = ta_module.analyze(symbol, asset_type)

        if signal:
            await msg.edit_text(
                f"📈 *Análisis Técnico*\n\n{signal.summary}\n\n"
                f"⚠️ _Esto NO es consejo financiero. Son indicadores matemáticos._",
                parse_mode="Markdown",
            )
        else:
            await msg.edit_text(f"❌ No se pudo analizar {symbol}. Verifica el símbolo.")

    async def cmd_summary(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Resumen de todos los activos monitoreados."""
        if not self._is_authorized(update):
            return

        active = self.alert_manager.get_active_alerts()
        if not active:
            await update.message.reply_text("📭 No hay alertas activas para resumir.")
            return

        msg = await update.message.reply_text("⏳ Generando resumen...")

        lines = ["📋 *Resumen de Mercado*\n"]
        for alert in active:
            price_data = self.price_monitor.get_price(alert.symbol, alert.asset_type)
            if price_data:
                price = price_data.price
                # Distancia a objetivos
                tp_dist = ((alert.take_profit - price) / price) * 100
                sl_dist = ((price - alert.stop_loss) / price) * 100

                status = "🟢" if tp_dist > 0 and sl_dist > 0 else "🟡" if tp_dist < 2 or sl_dist < 2 else "🔴"

                change_str = f" ({price_data.change_24h:+.2f}%)" if price_data.change_24h else ""
                lines.append(
                    f"{status} *{alert.symbol}*: ${price:,.4f}{change_str}\n"
                    f"  ↗️ TP: ${alert.take_profit:,.4f} ({tp_dist:+.1f}%)\n"
                    f"  ↘️ SL: ${alert.stop_loss:,.4f} (-{sl_dist:.1f}%)\n"
                )
            else:
                lines.append(f"❓ *{alert.symbol}*: Sin datos\n")

        await msg.edit_text("\n".join(lines), parse_mode="Markdown")

    # ============================================================
    # MONITOREO EN BACKGROUND
    # ============================================================

    async def check_all_alerts(self, context: ContextTypes.DEFAULT_TYPE):
        """Job periódico: revisa todos los precios vs alertas."""
        for alert in self.alert_manager.get_active_alerts():
            price_data = self.price_monitor.get_price(alert.symbol, alert.asset_type)
            if not price_data:
                continue

            triggered = self.alert_manager.check_price(alert, price_data)
            if triggered and self.authorized_chat_ids:
                for chat_id in self.authorized_chat_ids:
                    try:
                        await context.bot.send_message(
                            chat_id=chat_id,
                            text=triggered.message,
                            parse_mode="Markdown",
                        )
                        logger.info(f"Alerta enviada a {chat_id}: {triggered.trigger_type} para {alert.symbol}")
                    except Exception as e:
                        logger.error(f"Error enviando alerta a {chat_id}: {e}")

    # ============================================================
    # INICIAR BOT
    # ============================================================

    def run(self):
        """Inicia el bot."""
        if not self.token:
            logger.error("TELEGRAM_BOT_TOKEN no configurado!")
            return

        self.app = Application.builder().token(self.token).build()

        # Comandos simples
        self.app.add_handler(CommandHandler("start", self.cmd_start))
        self.app.add_handler(CommandHandler("ayuda", self.cmd_start))
        self.app.add_handler(CommandHandler("miid", self.cmd_my_id))
        self.app.add_handler(CommandHandler("precio", self.cmd_price))
        self.app.add_handler(CommandHandler("alertas", self.cmd_alerts))
        self.app.add_handler(CommandHandler("eliminar", self.cmd_remove))
        self.app.add_handler(CommandHandler("analisis", self.cmd_analysis))
        self.app.add_handler(CommandHandler("resumen", self.cmd_summary))

        # Flujo conversacional para agregar alerta
        conv_handler = ConversationHandler(
            entry_points=[CommandHandler("agregar", self.cmd_add_start)],
            states={
                SYMBOL: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.cmd_add_symbol)],
                ASSET_TYPE: [CallbackQueryHandler(self.cmd_add_type, pattern="^type_")],
                TAKE_PROFIT: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.cmd_add_tp)],
                STOP_LOSS: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.cmd_add_sl)],
            },
            fallbacks=[CommandHandler("cancelar", self.cmd_add_cancel)],
        )
        self.app.add_handler(conv_handler)

        # Job periódico de monitoreo
        interval = int(os.getenv("CHECK_INTERVAL", "60"))
        self.app.job_queue.run_repeating(
            self.check_all_alerts,
            interval=interval,
            first=10,  # Esperar 10s antes del primer chequeo
        )

        logger.info(f"🚀 Bot iniciado. Monitoreando cada {interval}s.")
        self.app.run_polling(drop_pending_updates=True)
