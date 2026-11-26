# 🤖 Trading Alert Bot para Telegram

Bot de alertas de trading que monitorea precios de **criptomonedas**, **acciones** y **forex** en tiempo real. Envía notificaciones a Telegram cuando se alcanzan niveles de Take Profit o Stop Loss.

## ⚠️ DISCLAIMER

> **Este bot NO predice precios ni garantiza ganancias.**  
> Proporciona alertas basadas en umbrales que TÚ configuras e indicadores técnicos matemáticos.  
> Toda decisión de inversión es responsabilidad del usuario.

---

## 🛠️ Funcionalidades

| Función | Descripción |
|---------|-------------|
| 📊 Monitoreo de precios | Crypto (Binance), Acciones y Forex (Yahoo Finance) |
| 🔔 Alertas automáticas | Notifica al cruzar Take Profit o Stop Loss |
| 📈 Análisis técnico | RSI, MACD, SMA, Bollinger Bands |
| 🛡️ Anti-spam | No repite la misma alerta en 15 minutos |
| ➕ Gestión via chat | Agregar/eliminar alertas desde Telegram |

---

## 📱 Comandos del Bot

| Comando | Descripción |
|---------|-------------|
| `/start` | Bienvenida y ayuda |
| `/precio BTCUSDT` | Ver precio actual |
| `/alertas` | Listar alertas activas |
| `/agregar` | Crear nueva alerta (interactivo) |
| `/eliminar BTCUSDT` | Eliminar una alerta |
| `/analisis BTCUSDT` | Análisis técnico completo |
| `/resumen` | Resumen de todos los activos monitoreados |
| `/miid` | Ver tu Chat ID |

---

## 🚀 Guía de Instalación Paso a Paso

### Paso 1: Crear el Bot en Telegram

1. Abre Telegram y busca `@BotFather`
2. Envía `/newbot`
3. Ponle un nombre (ej: "Mi Bot de Trading")
4. Ponle un username (ej: `mi_trading_alert_bot`)
5. **Copia el token** que te da (algo como `7123456789:AAH...`)

### Paso 2: Obtener tu Chat ID

1. Busca `@userinfobot` en Telegram
2. Envía `/start`
3. **Copia el número** que te devuelve (ese es tu Chat ID)

### Paso 3: Configurar Binance (opcional, para crypto)

1. Ve a [Binance API Management](https://www.binance.com/en/my/settings/api-management)
2. Crea una nueva API Key
3. **Solo activa permisos de lectura** (Read Only)
4. Copia la API Key y el Secret

### Paso 4: Configurar el Bot

1. Copia el archivo de ejemplo:
   ```bash
   cp .env.example .env
   ```

2. Edita `.env` con tus datos:
   ```
   TELEGRAM_BOT_TOKEN=7123456789:AAHxxxxx
   TELEGRAM_CHAT_ID=123456789
   BINANCE_API_KEY=tu_key
   BINANCE_API_SECRET=tu_secret
   CHECK_INTERVAL=60
   ```

### Paso 5: Instalar y Ejecutar

```bash
# Instalar Python 3.11+ si no lo tienes
# https://www.python.org/downloads/

# Crear entorno virtual
python -m venv venv

# Activar entorno virtual
# Windows:
venv\Scripts\activate
# Linux/Mac:
source venv/bin/activate

# Instalar dependencias
pip install -r requirements.txt

# Ejecutar
python main.py
```

---

## ☁️ Opciones de Hosting (el bot necesita correr 24/7)

Como tu amiga solo tiene teléfono, aquí las opciones gratuitas o baratas:

### Opción 1: Railway.app (RECOMENDADO - Gratis)
1. Crea cuenta en [railway.app](https://railway.app) (puede ser desde el celular)
2. Conecta el repositorio de GitHub
3. Agrega las variables de entorno en el dashboard
4. Deploy automático

### Opción 2: Render.com (Gratis)
1. Crea cuenta en [render.com](https://render.com)
2. Crea un "Background Worker"
3. Conecta el repo
4. Deploy

### Opción 3: Google Cloud Run (Gratis hasta cierto uso)
```bash
gcloud run deploy trading-bot --source . --region us-central1
```

### Opción 4: VPS barato ($3-5/mes)
- [Hetzner](https://www.hetzner.com) - €3.29/mes
- [Contabo](https://contabo.com) - $4.99/mes

---

## 📂 Estructura del Proyecto

```
trading-alert-bot/
├── main.py                    # Punto de entrada
├── requirements.txt           # Dependencias
├── .env.example               # Plantilla de configuración
├── config/
│   └── alerts.json            # Configuración de alertas
└── src/
    ├── __init__.py
    ├── price_monitor.py       # Monitoreo de precios multi-fuente
    ├── technical_analysis.py  # Indicadores técnicos (RSI, MACD, etc.)
    ├── alert_manager.py       # Gestión de alertas y umbrales
    └── telegram_bot.py        # Bot de Telegram y comandos
```

---

## 🔧 Configurar Alertas

Edita `config/alerts.json` o usa `/agregar` en Telegram:

```json
{
  "alerts": [
    {
      "symbol": "BTCUSDT",
      "type": "crypto",
      "take_profit": 105000.00,
      "stop_loss": 95000.00,
      "enabled": true,
      "note": "Bitcoin - objetivo mensual"
    }
  ]
}
```

**Tipos de activos soportados:**
- `crypto` → Binance (BTCUSDT, ETHUSDT, SOLUSDT...)
- `stock` → Yahoo Finance (AAPL, TSLA, MSFT...)
- `forex` → Yahoo Finance (EURUSD=X, GBPUSD=X...)
