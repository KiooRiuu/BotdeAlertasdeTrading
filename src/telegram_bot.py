"""
Bot de Telegram visual para alertas de trading (soporta chats privados y grupos).
Incluye menú interactivo con botones para no depender de comandos escritos.
"""

import asyncio
import html
import logging
import os
import time

from telegram import (
    BotCommand,
    ForceReply,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from . import chart_generator
from . import technical_analysis as ta_module
from .alert_manager import AlertManager
from .market_scanner import MarketScanner, ScanReport
from .price_monitor import PriceMonitor

logger = logging.getLogger(__name__)

# Estados para flujos donde el usuario escribe un dato
CUSTOM_LOOKUP_SYMBOL, ADD_SYMBOL, ADD_TP, ADD_SL = range(4)

# Activos populares mostrados como botones rápidos
POPULAR_ASSETS = [
    ("🪙 BTC", "BTCUSDT", "crypto"),
    ("🪙 ETH", "ETHUSDT", "crypto"),
    ("🪙 SOL", "SOLUSDT", "crypto"),
    ("🪙 BNB", "BNBUSDT", "crypto"),
    ("📊 AAPL", "AAPL", "stock"),
    ("📊 TSLA", "TSLA", "stock"),
    ("📊 NVDA", "NVDA", "stock"),
    ("💱 EUR/USD", "EURUSD=X", "forex"),
]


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
        self.scanner = MarketScanner()
        self._last_strong_sent: dict[str, float] = {}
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
    # TECLADOS VISUALES (BOTONES)
    # ============================================================

    @staticmethod
    def _main_menu_keyboard() -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [
                InlineKeyboardButton("🏆 Top 10 Ahora", callback_data="menu|top10"),
                InlineKeyboardButton("📋 Resumen Alertas", callback_data="menu|summary"),
            ],
            [
                InlineKeyboardButton("💵 Ver Precio", callback_data="menu|price"),
                InlineKeyboardButton("📈 Análisis + Gráfico", callback_data="menu|ta"),
            ],
            [
                InlineKeyboardButton("➕ Nueva Alerta", callback_data="menu|add"),
                InlineKeyboardButton("🔔 Mis Alertas", callback_data="menu|alerts"),
            ],
            [
                InlineKeyboardButton("🗑️ Eliminar Alerta", callback_data="menu|remove"),
            ],
        ])

    @staticmethod
    def _back_menu_keyboard() -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Menú Principal", callback_data="menu|home")]])

    @staticmethod
    def _asset_picker_keyboard(action_prefix: str) -> InlineKeyboardMarkup:
        """Genera cuadrícula de activos populares + botón de escribir otro."""
        rows = []
        for i in range(0, len(POPULAR_ASSETS), 2):
            pair = POPULAR_ASSETS[i : i + 2]
            rows.append([
                InlineKeyboardButton(label, callback_data=f"{action_prefix}|{sym}|{atype}")
                for label, sym, atype in pair
            ])
        rows.append([InlineKeyboardButton("✍️ Escribir otro símbolo", callback_data=f"{action_prefix}_custom")])
        rows.append([InlineKeyboardButton("🏠 Menú Principal", callback_data="menu|home")])
        return InlineKeyboardMarkup(rows)

    @staticmethod
    def _main_menu_text() -> str:
        return (
            "🤖 <b>Bot de Alertas de Trading</b>\n\n"
            "Elige una opción tocando los botones:\n\n"
            "⚠️ <i>Aviso: Las alertas y señales técnicas son informativas, no predicciones seguras.</i>"
        )

    # ============================================================
    # FORMATO DE RESPUESTAS
    # ============================================================

    def _format_price_message(self, symbol: str, asset_type: str) -> str:
        price_data = self.price_monitor.get_price(symbol, asset_type)
        if not price_data:
            return f"❌ No se pudo obtener el precio de <b>{html.escape(symbol)}</b>."

        change_str = ""
        if price_data.change_24h is not None:
            emoji = "📈" if price_data.change_24h >= 0 else "📉"
            change_str = f"\n{emoji} Cambio 24h: <b>{price_data.change_24h:+.2f}%</b>"

        extra = ""
        if price_data.high_24h:
            extra += f"\n🔺 Máximo 24h: ${price_data.high_24h:,.4f}"
        if price_data.low_24h:
            extra += f"\n🔻 Mínimo 24h: ${price_data.low_24h:,.4f}"

        return (
            f"💰 <b>{html.escape(symbol)}</b>\n\n"
            f"💵 Precio actual: <b>${price_data.price:,.4f}</b>"
            f"{change_str}{extra}\n"
            f"📡 Fuente: {html.escape(price_data.source)}"
        )

    def _format_alerts_message(self) -> str:
        active = self.alert_manager.get_active_alerts()
        if not active:
            return "📭 No hay alertas activas.\nPulsa <b>➕ Nueva Alerta</b> para crear una."

        lines = ["🔔 <b>Alertas Activas:</b>\n"]
        for a in active:
            emoji = {"crypto": "🪙", "stock": "📊", "forex": "💱"}.get(a.asset_type, "📌")
            note = f"\n  📝 {html.escape(a.note)}" if a.note else ""
            lines.append(
                f"{emoji} <b>{html.escape(a.symbol)}</b>\n"
                f"  🟢 Vender arriba (TP): <b>${a.take_profit:,.4f}</b>\n"
                f"  🔴 Vender abajo (SL): <b>${a.stop_loss:,.4f}</b>{note}\n"
            )
        return "\n".join(lines)

    def _format_top10_message(self, report: ScanReport) -> str:
        """Formatea el reporte del Top 10 con recomendaciones, TP/SL y entradas/salidas."""
        lines = ["🏆 <b>TOP 10 MEJORES ACTIVOS PARA TRADING AHORA</b>\n"]

        if report.entered or report.exited:
            ent = ", ".join(report.entered) if report.entered else "Ninguno"
            ex = ", ".join(report.exited) if report.exited else "Ninguno"
            lines.append(f"🆕 <b>Entraron al Top:</b> {html.escape(ent)}")
            lines.append(f"🚪 <b>Salieron del Top:</b> {html.escape(ex)}\n")

        action_label = {
            "COMPRA_FUERTE": "🟢 COMPRAR FUERTE",
            "COMPRA": "🟢 COMPRAR",
            "NEUTRAL": "🟡 ESPERAR",
            "VENTA": "🔴 VENDER",
            "VENTA_FUERTE": "🔴 VENDER FUERTE",
        }

        for item in report.top10:
            sig = item.signal
            if item.rank_delta is None and report.entered:
                move = "🆕"
            elif item.rank_delta and item.rank_delta > 0:
                move = f"▲+{item.rank_delta}"
            elif item.rank_delta and item.rank_delta < 0:
                move = f"▼{item.rank_delta}"
            else:
                move = "•"

            balance = f" | Bal: {item.price_diff_pct:+.1f}%" if item.price_diff_pct is not None else ""
            lines.append(
                f"<b>{item.rank}. {html.escape(sig.symbol)}</b> ({move}) — ${sig.price:,.2f} ({sig.change_pct:+.1f}%{balance})\n"
                f"   {action_label.get(sig.signal, sig.signal)} | RSI {sig.rsi:.0f}\n"
                f"   🎯 TP: <b>${sig.suggested_tp:,.2f}</b>  |  🛑 SL: <b>${sig.suggested_sl:,.2f}</b>"
            )

        lines.append("\n⚠️ <i>Señales técnicas automáticas; no garantizan resultados.</i>")
        return "\n".join(lines)

    @staticmethod
    def _top10_action_keyboard(report: ScanReport) -> InlineKeyboardMarkup:
        """Botones para vigilar o ver gráfico del Top 3 con 1 toque."""
        rows = []
        watch_row = []
        for item in report.top10[:2]:
            s = item.signal
            watch_row.append(
                InlineKeyboardButton(
                    f"🔔 Vigilar #{item.rank} {s.symbol}",
                    callback_data=f"addpct|{s.symbol}|{s.asset_type}|{s.suggested_tp}|{s.suggested_sl}",
                )
            )
        if watch_row:
            rows.append(watch_row)
        if report.top10:
            top1 = report.top10[0].signal
            rows.append([
                InlineKeyboardButton(f"📊 Gráfico #{1} ({top1.symbol})", callback_data=f"chart|{top1.symbol}|{top1.asset_type}"),
                InlineKeyboardButton("🏠 Menú Principal", callback_data="menu|home"),
            ])
        else:
            rows.append([InlineKeyboardButton("🏠 Menú Principal", callback_data="menu|home")])
        return InlineKeyboardMarkup(rows)

    async def _send_top10_to_chat(self, bot, chat_id: str | int):
        """Genera y envía el gráfico del Top 10 + detalle + gráfico del #1."""
        report = await asyncio.to_thread(self.scanner.scan_market)
        if not report.top10:
            await bot.send_message(chat_id=chat_id, text="❌ No se pudo escanear el mercado ahora.")
            return

        top10_img = await asyncio.to_thread(chart_generator.generate_top10_chart, report)
        caption = "📊 <b>Reporte Automático Top 10 Trading</b>"
        if report.entered:
            caption += f"\n🆕 Entraron: {html.escape(', '.join(report.entered[:5]))}"
        if report.exited:
            caption += f"\n🚪 Salieron: {html.escape(', '.join(report.exited[:5]))}"

        await bot.send_photo(chat_id=chat_id, photo=top10_img, caption=caption, parse_mode="HTML")
        await bot.send_message(
            chat_id=chat_id,
            text=self._format_top10_message(report),
            reply_markup=self._top10_action_keyboard(report),
            parse_mode="HTML",
        )

        # Enviar gráfico detallado del #1
        top1_sig = report.top10[0].signal
        if top1_sig.history is not None:
            asset_img = await asyncio.to_thread(chart_generator.generate_asset_chart, top1_sig)
            await bot.send_photo(
                chat_id=chat_id,
                photo=asset_img,
                caption=(
                    f"🥇 <b>#1 {html.escape(top1_sig.symbol)}</b> — ${top1_sig.price:,.2f}\n"
                    f"🎯 TP sugerido: ${top1_sig.suggested_tp:,.2f} | 🛑 SL sugerido: ${top1_sig.suggested_sl:,.2f}"
                ),
                parse_mode="HTML",
            )

    def _format_summary_message(self) -> str:
        active = self.alert_manager.get_active_alerts()
        if not active:
            return "📭 No hay alertas activas para resumir."

        lines = ["📋 <b>Resumen de Mercado</b>\n"]
        for alert in active:
            price_data = self.price_monitor.get_price(alert.symbol, alert.asset_type)
            if price_data:
                price = price_data.price
                tp_dist = ((alert.take_profit - price) / price) * 100
                sl_dist = ((price - alert.stop_loss) / price) * 100
                status = "🟢" if tp_dist > 0 and sl_dist > 0 else "🟡" if tp_dist < 2 or sl_dist < 2 else "🔴"
                change_str = f" ({price_data.change_24h:+.2f}%)" if price_data.change_24h is not None else ""
                lines.append(
                    f"{status} <b>{html.escape(alert.symbol)}</b>: ${price:,.4f}{change_str}\n"
                    f"  ↗️ TP: ${alert.take_profit:,.4f} ({tp_dist:+.1f}%)\n"
                    f"  ↘️ SL: ${alert.stop_loss:,.4f} (-{sl_dist:.1f}%)\n"
                )
            else:
                lines.append(f"❓ <b>{html.escape(alert.symbol)}</b>: Sin datos\n")
        return "\n".join(lines)

    # ============================================================
    # COMANDOS DIRECTOS (/start, /menu, etc.)
    # ============================================================

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Despliega automáticamente el menú visual de botones."""
        if not self._is_authorized(update):
            await update.message.reply_text("⛔ No autorizado.")
            return

        await update.message.reply_text(
            self._main_menu_text(),
            reply_markup=self._main_menu_keyboard(),
            parse_mode="HTML",
        )

    async def cmd_my_id(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Muestra el chat ID del usuario o grupo actual."""
        chat_type = update.effective_chat.type
        label = "del grupo" if chat_type in ("group", "supergroup") else "de este chat"
        await update.message.reply_text(
            f"🆔 El Chat ID {label} es: <code>{update.effective_chat.id}</code>",
            parse_mode="HTML",
        )

    async def cmd_price(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        if not context.args:
            await update.message.reply_text(
                "💵 Elige un activo para ver su precio:",
                reply_markup=self._asset_picker_keyboard("price"),
            )
            return

        symbol, asset_type = self.price_monitor.resolve_symbol(" ".join(context.args))
        msg = await update.message.reply_text(f"⏳ Obteniendo precio de {html.escape(symbol)}...", parse_mode="HTML")
        await msg.edit_text(
            self._format_price_message(symbol, asset_type),
            reply_markup=self._back_menu_keyboard(),
            parse_mode="HTML",
        )

    async def cmd_alerts(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        await update.message.reply_text(
            self._format_alerts_message(),
            reply_markup=self._back_menu_keyboard(),
            parse_mode="HTML",
        )

    async def cmd_remove(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        if not context.args:
            await self._send_remove_menu(update.message, is_edit=False)
            return

        symbol = context.args[0].upper()
        if self.alert_manager.remove_alert(symbol):
            await update.message.reply_text(f"✅ Alerta para <b>{html.escape(symbol)}</b> eliminada.", reply_markup=self._back_menu_keyboard(), parse_mode="HTML")
        else:
            await update.message.reply_text(f"❌ No se encontró alerta para <b>{html.escape(symbol)}</b>.", reply_markup=self._back_menu_keyboard(), parse_mode="HTML")

    async def cmd_analysis(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        if not context.args:
            await update.message.reply_text(
                "📈 Elige un activo para analizar:",
                reply_markup=self._asset_picker_keyboard("ta"),
            )
            return

        symbol, asset_type = self.price_monitor.resolve_symbol(" ".join(context.args))
        msg = await update.message.reply_text(f"⏳ Analizando {html.escape(symbol)}...", parse_mode="HTML")
        signal = await asyncio.to_thread(ta_module.analyze, symbol, asset_type)
        if signal:
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton(f"🔔 Vigilar con TP/SL sugerido", callback_data=f"addpct|{signal.symbol}|{signal.asset_type}|{signal.suggested_tp}|{signal.suggested_sl}")],
                [InlineKeyboardButton("🏠 Menú Principal", callback_data="menu|home")],
            ])
            await msg.delete()
            if signal.history is not None:
                chart_img = await asyncio.to_thread(chart_generator.generate_asset_chart, signal)
                await update.message.reply_photo(photo=chart_img)
            await update.message.reply_text(
                f"📈 <b>Análisis Técnico</b>\n\n{html.escape(signal.summary)}\n\n"
                f"⚠️ <i>Esto NO es consejo financiero. Son indicadores matemáticos.</i>",
                reply_markup=kb,
                parse_mode="HTML",
            )
        else:
            await msg.edit_text(
                f"❌ No se pudo analizar <b>{html.escape(symbol)}</b>. Verifica el símbolo.",
                reply_markup=self._back_menu_keyboard(),
                parse_mode="HTML",
            )

    async def cmd_top10(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        msg = await update.message.reply_text("⏳ Escaneando el mercado y generando gráficos del Top 10...")
        await self._send_top10_to_chat(context.bot, update.effective_chat.id)
        await msg.delete()

    async def cmd_summary(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        msg = await update.message.reply_text("⏳ Generando resumen...")
        await msg.edit_text(
            self._format_summary_message(),
            reply_markup=self._back_menu_keyboard(),
            parse_mode="HTML",
        )

    # ============================================================
    # MENÚ VISUAL Y NAVEGACIÓN POR BOTONES
    # ============================================================

    async def _send_remove_menu(self, message, is_edit: bool = True):
        active = self.alert_manager.get_active_alerts()
        if not active:
            text = "📭 No hay alertas activas para eliminar."
            kb = self._back_menu_keyboard()
        else:
            text = "🗑️ <b>Toca la alerta que deseas eliminar:</b>"
            rows = [
                [InlineKeyboardButton(f"❌ {a.symbol} (TP ${a.take_profit:,.2f} / SL ${a.stop_loss:,.2f})", callback_data=f"del|{a.symbol}")]
                for a in active
            ]
            rows.append([InlineKeyboardButton("🏠 Menú Principal", callback_data="menu|home")])
            kb = InlineKeyboardMarkup(rows)

        if is_edit:
            await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        else:
            await message.reply_text(text, reply_markup=kb, parse_mode="HTML")

    async def cb_menu_router(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Maneja los botones del menú principal y acciones de un toque."""
        query = update.callback_query
        if not self._is_authorized(update):
            await query.answer("⛔ No autorizado", show_alert=True)
            return
        await query.answer()

        parts = query.data.split("|")
        section = parts[0]

        if section == "menu":
            sub = parts[1]
            if sub == "home":
                await query.edit_message_text(self._main_menu_text(), reply_markup=self._main_menu_keyboard(), parse_mode="HTML")
            elif sub == "price":
                await query.edit_message_text("💵 <b>Ver Precio</b>\nElige un activo:", reply_markup=self._asset_picker_keyboard("price"), parse_mode="HTML")
            elif sub == "ta":
                await query.edit_message_text("📈 <b>Análisis Técnico</b>\nElige un activo:", reply_markup=self._asset_picker_keyboard("ta"), parse_mode="HTML")
            elif sub == "add":
                await query.edit_message_text("➕ <b>Nueva Alerta</b>\nElige el activo a vigilar:", reply_markup=self._asset_picker_keyboard("add"), parse_mode="HTML")
            elif sub == "alerts":
                await query.edit_message_text(self._format_alerts_message(), reply_markup=self._back_menu_keyboard(), parse_mode="HTML")
            elif sub == "summary":
                await query.edit_message_text("⏳ Generando resumen...")
                await query.edit_message_text(self._format_summary_message(), reply_markup=self._back_menu_keyboard(), parse_mode="HTML")
            elif sub == "top10":
                await query.edit_message_text("⏳ Escaneando el mercado y generando gráficos del Top 10...")
                await self._send_top10_to_chat(context.bot, query.message.chat_id)
                await query.delete_message()
            elif sub == "remove":
                await self._send_remove_menu(query.message, is_edit=True)

        elif section == "chart" and len(parts) == 3:
            _, symbol, asset_type = parts
            signal = await asyncio.to_thread(ta_module.analyze, symbol, asset_type)
            if signal and signal.history is not None:
                img = await asyncio.to_thread(chart_generator.generate_asset_chart, signal)
                await context.bot.send_photo(
                    chat_id=query.message.chat_id,
                    photo=img,
                    caption=f"📊 <b>{html.escape(symbol)}</b> | TP: ${signal.suggested_tp:,.2f} | SL: ${signal.suggested_sl:,.2f}",
                    parse_mode="HTML",
                )
            else:
                await query.message.reply_text(f"❌ No hay datos suficientes para graficar {html.escape(symbol)}.")

        elif section == "price" and len(parts) == 3:
            _, symbol, asset_type = parts
            await query.edit_message_text(f"⏳ Obteniendo precio de {html.escape(symbol)}...", parse_mode="HTML")
            await query.edit_message_text(
                self._format_price_message(symbol, asset_type),
                reply_markup=self._back_menu_keyboard(),
                parse_mode="HTML",
            )

        elif section == "ta" and len(parts) == 3:
            _, symbol, asset_type = parts
            await query.edit_message_text(f"⏳ Analizando {html.escape(symbol)}...", parse_mode="HTML")
            signal = await asyncio.to_thread(ta_module.analyze, symbol, asset_type)
            if signal:
                kb = InlineKeyboardMarkup([
                    [InlineKeyboardButton("🔔 Vigilar con TP/SL sugerido", callback_data=f"addpct|{signal.symbol}|{signal.asset_type}|{signal.suggested_tp}|{signal.suggested_sl}")],
                    [InlineKeyboardButton("🏠 Menú Principal", callback_data="menu|home")],
                ])
                await query.delete_message()
                if signal.history is not None:
                    img = await asyncio.to_thread(chart_generator.generate_asset_chart, signal)
                    await context.bot.send_photo(chat_id=query.message.chat_id, photo=img)
                await context.bot.send_message(
                    chat_id=query.message.chat_id,
                    text=(
                        f"📈 <b>Análisis Técnico</b>\n\n{html.escape(signal.summary)}\n\n"
                        f"⚠️ <i>Esto NO es consejo financiero. Son indicadores matemáticos.</i>"
                    ),
                    reply_markup=kb,
                    parse_mode="HTML",
                )
            else:
                await query.edit_message_text(f"❌ No se pudo analizar <b>{html.escape(symbol)}</b>.", reply_markup=self._back_menu_keyboard(), parse_mode="HTML")

        elif section == "del" and len(parts) == 2:
            symbol = parts[1]
            self.alert_manager.remove_alert(symbol)
            await query.edit_message_text(
                f"✅ Alerta para <b>{html.escape(symbol)}</b> eliminada.",
                reply_markup=self._back_menu_keyboard(),
                parse_mode="HTML",
            )

        elif section == "add" and len(parts) == 3:
            _, symbol, asset_type = parts
            await self._show_alert_threshold_options(query.message, symbol, asset_type, is_edit=True)

        elif section == "addpct" and len(parts) == 5:
            _, symbol, asset_type, tp_str, sl_str = parts
            tp, sl = float(tp_str), float(sl_str)
            alert = self.alert_manager.add_alert(symbol=symbol, asset_type=asset_type, take_profit=tp, stop_loss=sl)
            await query.edit_message_text(
                f"✅ <b>Alerta creada:</b>\n\n"
                f"📌 {html.escape(alert.symbol)} ({html.escape(alert.asset_type)})\n"
                f"🟢 Vender arriba (TP): <b>${alert.take_profit:,.4f}</b>\n"
                f"🔴 Vender abajo (SL): <b>${alert.stop_loss:,.4f}</b>\n\n"
                f"El bot avisará cuando el precio cruce estos topes.",
                reply_markup=self._back_menu_keyboard(),
                parse_mode="HTML",
            )

    async def _show_alert_threshold_options(self, message, symbol: str, asset_type: str, is_edit: bool):
        """Muestra topes rápidos (+5%/-3%, etc.) según precio actual + opción manual."""
        price_data = self.price_monitor.get_price(symbol, asset_type)
        rows = []
        price_info = ""

        if price_data and price_data.price > 0:
            p = price_data.price
            price_info = f"\n💵 Precio actual: <b>${p:,.4f}</b>\n"
            presets = [(5, 3), (10, 5), (15, 8)]
            for up_pct, down_pct in presets:
                tp = round(p * (1 + up_pct / 100), 4)
                sl = round(p * (1 - down_pct / 100), 4)
                rows.append([
                    InlineKeyboardButton(
                        f"🎯 +{up_pct}% (${tp:,.2f}) / -{down_pct}% (${sl:,.2f})",
                        callback_data=f"addpct|{symbol}|{asset_type}|{tp}|{sl}",
                    )
                ])

        rows.append([InlineKeyboardButton("✍️ Escribir topes exactos", callback_data=f"addexact|{symbol}|{asset_type}")])
        rows.append([InlineKeyboardButton("🏠 Menú Principal", callback_data="menu|home")])

        text = f"➕ <b>Nueva Alerta: {html.escape(symbol)}</b>{price_info}\nElige unos topes automáticos o escríbelos exactos:"
        kb = InlineKeyboardMarkup(rows)
        if is_edit:
            await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        else:
            await message.reply_text(text, reply_markup=kb, parse_mode="HTML")

    # ============================================================
    # FLUJOS CONVERSACIONALES (PARA ESCRIBIR SÍMBOLOS O PRECIOS)
    # ============================================================

    async def cb_custom_lookup_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Pide escribir un símbolo cuando elige 'Escribir otro' en Precio o Análisis."""
        query = update.callback_query
        if not self._is_authorized(update):
            await query.answer("⛔ No autorizado", show_alert=True)
            return ConversationHandler.END
        await query.answer()

        action = "price" if query.data.startswith("price") else "ta"
        context.user_data["lookup_action"] = action
        await query.message.reply_text(
            "✍️ Escribe el símbolo o nombre (ej: <code>KO</code>, <code>Coca Cola</code>, <code>BTCUSDT</code>, <code>EURUSD=X</code>):",
            reply_markup=ForceReply(selective=True),
            parse_mode="HTML",
        )
        return CUSTOM_LOOKUP_SYMBOL

    async def msg_custom_lookup_symbol(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        symbol, asset_type = self.price_monitor.resolve_symbol(update.message.text)
        action = context.user_data.pop("lookup_action", "price")

        if action == "price":
            msg = await update.message.reply_text(f"⏳ Obteniendo precio de {html.escape(symbol)}...", parse_mode="HTML")
            await msg.edit_text(
                self._format_price_message(symbol, asset_type),
                reply_markup=self._back_menu_keyboard(),
                parse_mode="HTML",
            )
        else:
            msg = await update.message.reply_text(f"⏳ Analizando {html.escape(symbol)}...", parse_mode="HTML")
            signal = ta_module.analyze(symbol, asset_type)
            if signal:
                text = (
                    f"📈 <b>Análisis Técnico</b>\n\n{html.escape(signal.summary)}\n\n"
                    f"⚠️ <i>Esto NO es consejo financiero. Son indicadores matemáticos.</i>"
                )
            else:
                text = f"❌ No se pudo analizar <b>{html.escape(symbol)}</b>."
            await msg.edit_text(text, reply_markup=self._back_menu_keyboard(), parse_mode="HTML")

        return ConversationHandler.END

    async def cmd_add_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/agregar desde comando: rápido en 1 línea o menú visual."""
        if not self._is_authorized(update):
            return ConversationHandler.END

        if len(context.args) >= 3:
            raw_symbol = context.args[0].upper().strip()
            try:
                tp = float(context.args[1].replace(",", "").strip())
                sl = float(context.args[2].replace(",", "").strip())
            except ValueError:
                await update.message.reply_text("❌ Formato inválido. Ejemplo: <code>/agregar BTCUSDT 105000 95000</code>", parse_mode="HTML")
                return ConversationHandler.END

            symbol, asset_type = self.price_monitor.resolve_symbol(raw_symbol)
            alert = self.alert_manager.add_alert(symbol=symbol, asset_type=asset_type, take_profit=tp, stop_loss=sl)
            await update.message.reply_text(
                f"✅ <b>Alerta creada:</b>\n\n"
                f"📌 {html.escape(alert.symbol)} ({html.escape(alert.asset_type)})\n"
                f"🟢 Take Profit: <b>${alert.take_profit:,.4f}</b>\n"
                f"🔴 Stop Loss: <b>${alert.stop_loss:,.4f}</b>",
                reply_markup=self._back_menu_keyboard(),
                parse_mode="HTML",
            )
            return ConversationHandler.END

        await update.message.reply_text(
            "➕ <b>Nueva Alerta</b>\nElige el activo a vigilar:",
            reply_markup=self._asset_picker_keyboard("add"),
            parse_mode="HTML",
        )
        return ConversationHandler.END

    async def cb_add_custom_symbol(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        if not self._is_authorized(update):
            await query.answer("⛔ No autorizado", show_alert=True)
            return ConversationHandler.END
        await query.answer()

        await query.message.reply_text(
            "✍️ Escribe el símbolo o nombre para la alerta (ej: <code>KO</code>, <code>Coca Cola</code>, <code>BTCUSDT</code>, <code>EURUSD=X</code>):",
            reply_markup=ForceReply(selective=True),
            parse_mode="HTML",
        )
        return ADD_SYMBOL

    async def msg_add_custom_symbol(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        symbol, asset_type = self.price_monitor.resolve_symbol(update.message.text)
        await self._show_alert_threshold_options(update.message, symbol, asset_type, is_edit=False)
        return ConversationHandler.END

    async def cb_add_exact_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        if not self._is_authorized(update):
            await query.answer("⛔ No autorizado", show_alert=True)
            return ConversationHandler.END
        await query.answer()

        _, symbol, asset_type = query.data.split("|")
        context.user_data["new_alert"] = {"symbol": symbol, "asset_type": asset_type}
        await query.message.reply_text(
            f"💰 <b>{html.escape(symbol)}</b>\nEscribe el precio de <b>Take Profit</b> (tope arriba para vender):",
            reply_markup=ForceReply(selective=True),
            parse_mode="HTML",
        )
        return ADD_TP

    async def msg_add_tp(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            tp = float(update.message.text.replace(",", "").strip())
            alert_data = context.user_data.setdefault("new_alert", {})
            alert_data["take_profit"] = tp
            await update.message.reply_text(
                f"🟢 Take Profit: <b>${tp:,.4f}</b>\n\n🛑 Ahora escribe el precio de <b>Stop Loss</b> (tope abajo para limitar pérdida):",
                reply_markup=ForceReply(selective=True),
                parse_mode="HTML",
            )
            return ADD_SL
        except ValueError:
            await update.message.reply_text(
                "❌ Número inválido. Escribe solo el precio (ej: <code>123.03</code>):",
                reply_markup=ForceReply(selective=True),
                parse_mode="HTML",
            )
            return ADD_TP

    async def msg_add_sl(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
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
                f"✅ <b>Alerta creada:</b>\n\n"
                f"📌 {html.escape(alert.symbol)} ({html.escape(alert.asset_type)})\n"
                f"🟢 Take Profit: <b>${alert.take_profit:,.4f}</b>\n"
                f"🔴 Stop Loss: <b>${sl:,.4f}</b>\n\n"
                f"El bot avisará cuando el precio cruce estos topes.",
                reply_markup=self._back_menu_keyboard(),
                parse_mode="HTML",
            )
            return ConversationHandler.END
        except ValueError:
            await update.message.reply_text(
                "❌ Número inválido. Escribe solo el precio (ej: <code>120.00</code>):",
                reply_markup=ForceReply(selective=True),
                parse_mode="HTML",
            )
            return ADD_SL

    async def cmd_cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        context.user_data.pop("new_alert", None)
        context.user_data.pop("lookup_action", None)
        await update.message.reply_text("❌ Operación cancelada.", reply_markup=self._back_menu_keyboard())
        return ConversationHandler.END

    async def cb_abort_to_menu(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Sale de cualquier flujo de texto si el usuario pulsa un botón del menú."""
        context.user_data.pop("new_alert", None)
        context.user_data.pop("lookup_action", None)
        await self.cb_menu_router(update, context)
        return ConversationHandler.END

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
                        )
                        logger.info(f"Alerta enviada a {chat_id}: {triggered.trigger_type} para {alert.symbol}")
                    except Exception as e:
                        logger.error(f"Error enviando alerta a {chat_id}: {e}")

    async def auto_market_report(self, context: ContextTypes.DEFAULT_TYPE):
        """Job autónomo: envía Top 10, gráficos y cambios sin que nadie lo pida."""
        if not self.authorized_chat_ids:
            return

        report = await asyncio.to_thread(self.scanner.scan_market)
        if not report.top10:
            return

        top10_img = await asyncio.to_thread(chart_generator.generate_top10_chart, report)
        top10_bytes = top10_img.getvalue()

        top1_sig = report.top10[0].signal
        top1_bytes = None
        if top1_sig.history is not None:
            top1_img = await asyncio.to_thread(chart_generator.generate_asset_chart, top1_sig)
            top1_bytes = top1_img.getvalue()

        caption = "🤖 <b>Reporte Automático Top 10 Trading</b>"
        if report.entered:
            caption += f"\n🆕 Entraron al Top: {html.escape(', '.join(report.entered[:5]))}"
        if report.exited:
            caption += f"\n🚪 Salieron del Top: {html.escape(', '.join(report.exited[:5]))}"

        text_body = self._format_top10_message(report)
        kb = self._top10_action_keyboard(report)

        for chat_id in self.authorized_chat_ids:
            try:
                await context.bot.send_photo(chat_id=chat_id, photo=top10_bytes, caption=caption, parse_mode="HTML")
                await context.bot.send_message(chat_id=chat_id, text=text_body, reply_markup=kb, parse_mode="HTML")
                if top1_bytes:
                    await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=top1_bytes,
                        caption=(
                            f"🥇 <b>Destacado #1: {html.escape(top1_sig.symbol)}</b> (${top1_sig.price:,.2f})\n"
                            f"🎯 TP: ${top1_sig.suggested_tp:,.2f} | 🛑 SL: ${top1_sig.suggested_sl:,.2f}"
                        ),
                        parse_mode="HTML",
                    )
                logger.info(f"Reporte automático Top 10 enviado a {chat_id}")
            except Exception as e:
                logger.error(f"Error enviando reporte automático a {chat_id}: {e}")

        # Avisos extra proactivos si hay señales extremas (con cooldown de 4h)
        now = time.time()
        for sig in report.strong_alerts[:3]:
            if now - self._last_strong_sent.get(sig.symbol, 0) < 14400:
                continue
            self._last_strong_sent[sig.symbol] = now
            emoji = "🟢" if "COMPRA" in sig.signal else "🔴"
            alert_txt = (
                f"{emoji} <b>ALERTA AUTOMÁTICA: {html.escape(sig.symbol)}</b>\n"
                f"Señal: <b>{sig.signal.replace('_', ' ')}</b> (${sig.price:,.2f} | {sig.change_pct:+.2f}%)\n"
                f"🎯 TP sugerido: ${sig.suggested_tp:,.2f} | 🛑 SL sugerido: ${sig.suggested_sl:,.2f}"
            )
            for chat_id in self.authorized_chat_ids:
                try:
                    await context.bot.send_message(chat_id=chat_id, text=alert_txt, parse_mode="HTML")
                except Exception as e:
                    logger.error(f"Error enviando señal fuerte a {chat_id}: {e}")

    # ============================================================
    # INICIAR BOT
    # ============================================================

    @staticmethod
    async def _post_init(application: Application):
        """Registra los comandos en el botón Menú nativo de Telegram."""
        await application.bot.set_my_commands([
            BotCommand("menu", "Abrir menú visual con botones"),
            BotCommand("top10", "Ver Top 10 mejores activos ahora"),
            BotCommand("start", "Iniciar y mostrar menú"),
            BotCommand("precio", "Ver precio actual"),
            BotCommand("agregar", "Crear nueva alerta"),
            BotCommand("alertas", "Ver alertas activas"),
            BotCommand("analisis", "Análisis técnico + gráfico"),
            BotCommand("resumen", "Resumen de tus alertas"),
            BotCommand("miid", "Ver ID de este chat o grupo"),
        ])

    def run(self):
        """Inicia el bot."""
        if not self.token:
            logger.error("TELEGRAM_BOT_TOKEN no configurado!")
            return

        self.app = Application.builder().token(self.token).post_init(self._post_init).build()

        conv_fallbacks = [
            CommandHandler("cancelar", self.cmd_cancel),
            CallbackQueryHandler(self.cb_abort_to_menu, pattern=r"^(menu|price|ta|add|addpct|del|chart)\|"),
        ]

        # Flujos conversacionales (antes del router general de callbacks)
        lookup_conv = ConversationHandler(
            entry_points=[CallbackQueryHandler(self.cb_custom_lookup_start, pattern=r"^(price_custom|ta_custom)$")],
            states={
                CUSTOM_LOOKUP_SYMBOL: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.msg_custom_lookup_symbol)],
            },
            fallbacks=conv_fallbacks,
        )
        self.app.add_handler(lookup_conv)

        add_custom_conv = ConversationHandler(
            entry_points=[CallbackQueryHandler(self.cb_add_custom_symbol, pattern=r"^add_custom$")],
            states={
                ADD_SYMBOL: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.msg_add_custom_symbol)],
            },
            fallbacks=conv_fallbacks,
        )
        self.app.add_handler(add_custom_conv)

        add_exact_conv = ConversationHandler(
            entry_points=[CallbackQueryHandler(self.cb_add_exact_start, pattern=r"^addexact\|")],
            states={
                ADD_TP: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.msg_add_tp)],
                ADD_SL: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.msg_add_sl)],
            },
            fallbacks=conv_fallbacks,
        )
        self.app.add_handler(add_exact_conv)

        # Comandos
        self.app.add_handler(CommandHandler(["start", "menu", "ayuda"], self.cmd_start))
        self.app.add_handler(CommandHandler("top10", self.cmd_top10))
        self.app.add_handler(CommandHandler("miid", self.cmd_my_id))
        self.app.add_handler(CommandHandler("precio", self.cmd_price))
        self.app.add_handler(CommandHandler("alertas", self.cmd_alerts))
        self.app.add_handler(CommandHandler("agregar", self.cmd_add_start))
        self.app.add_handler(CommandHandler("eliminar", self.cmd_remove))
        self.app.add_handler(CommandHandler("analisis", self.cmd_analysis))
        self.app.add_handler(CommandHandler("resumen", self.cmd_summary))

        # Router visual de botones inline
        self.app.add_handler(CallbackQueryHandler(self.cb_menu_router))

        # Job periódico de monitoreo de alertas personales
        interval = int(os.getenv("CHECK_INTERVAL", "60"))
        self.app.job_queue.run_repeating(
            self.check_all_alerts,
            interval=interval,
            first=10,
        )

        # Job autónomo: reporte Top 10 + gráficos + entradas/salidas cada N minutos
        report_minutes = int(os.getenv("REPORT_INTERVAL_MINUTES", "120"))
        self.app.job_queue.run_repeating(
            self.auto_market_report,
            interval=report_minutes * 60,
            first=20,
        )

        logger.info(f"🚀 Bot iniciado. Alertas cada {interval}s | Reporte Top 10 cada {report_minutes} min.")
        self.app.run_polling(drop_pending_updates=True)
