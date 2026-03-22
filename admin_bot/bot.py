import os
import requests
import logging
import json
from datetime import datetime
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes
from flask import Flask, request
from threading import Thread
import asyncio

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "YOUR_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", None)
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://prometheus:9090")

flask_app = Flask(__name__)

AVAILABLE_SERVICES = {}
user_selected_service = {}

async def detect_services():
    """Определить какие сервисы доступны"""
    global AVAILABLE_SERVICES
    services = {}
    
    try:
        resp = requests.get(
            f"{PROMETHEUS_URL}/api/v1/targets",
            timeout=5
        )
        targets_data = resp.json()
        
        if targets_data.get("status") == "success":
            active_targets = targets_data.get("data", {}).get("activeTargets", [])
            
            for target in active_targets:
                job_name = target.get("labels", {}).get("job", "")
                
                if job_name == "node_exporter":
                    services['node_exporter'] = {
                        'name': '🐧 Linux (node_exporter)',
                        'url': 'node_exporter:9100'
                    }
                    logger.info("✅ Обнаружен node_exporter")
                
                if job_name == "windows_exporter":
                    services['windows_exporter'] = {
                        'name': '🪟 Windows (windows_exporter)',
                        'url': '172.28.224.1:9182'
                    }
                    logger.info("✅ Обнаружен windows_exporter")
    
    except Exception as e:
        logger.error(f"Error detecting services: {e}")
    
    AVAILABLE_SERVICES = services
    return services

def get_icon(val, warn=70, crit=90):
    """Status icon based on value"""
    if val is None: return "❓"
    if val >= crit: return "🔴"
    if val >= warn: return "🟡"
    return "🟢"

def query_prometheus(promql: str) -> float:
    """Query Prometheus"""
    try:
        resp = requests.get(
            f"{PROMETHEUS_URL}/api/v1/query",
            params={"query": promql},
            timeout=5
        )
        resp.raise_for_status()
        result = resp.json()["data"]["result"]
        if result:
            return float(result[0]["value"][1])
    except Exception as e:
        logger.error(f"Prometheus error: {e}")
    return None

def get_linux_status():
    """Get Linux status"""
    cpu = query_prometheus('100 - (avg(rate(node_cpu_seconds_total{mode="idle"}[2m])) * 100)')
    ram = query_prometheus('(1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100')
    disk = query_prometheus('(1 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})) * 100')
    
    cpu_str = f"{cpu:.1f}%" if cpu is not None else "N/A"
    ram_str = f"{ram:.1f}%" if ram is not None else "N/A"
    disk_str = f"{disk:.1f}%" if disk is not None else "N/A"
    
    def get_status(val):
        if val is None: return None
        if val >= 90: return "critical"
        if val >= 70: return "warning"
        return "ok"
    
    cpu_status = get_status(cpu)
    ram_status = get_status(ram)
    disk_status = get_status(disk)
    
    if cpu_status == "ok":
        status_msg = "✅ Сервер қалыпты жұмыс істейді"
    elif cpu_status == "warning" and ram_status == "warning" and disk_status == "warning":
        status_msg = "🟡 Назар аударыңыз"
    elif cpu_status == "critical" or ram_status == "critical" or disk_status == "critical":
        status_msg = "🚨 Сервердің мәселелері бар!"
    else:
        status_msg = "⚠️ Кейбір метрикалар қолжетімсіз"
    
    msg = (
        f"📊 *Server Status (Linux)*\n\n"
        f"{get_icon(cpu)}  CPU:  `{cpu_str}`\n"
        f"{get_icon(ram)}  RAM:  `{ram_str}`\n"
        f"{get_icon(disk, 75, 85)}  Disk: `{disk_str}`\n\n"
        f"{status_msg}"
    )
    
    return msg

def get_linux_metrics():
    """Get detailed Linux metrics"""
    cpu = query_prometheus('100 - (avg(rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)')
    ram_used = query_prometheus('node_memory_MemTotal_bytes - node_memory_MemAvailable_bytes')
    ram_total = query_prometheus('node_memory_MemTotal_bytes')
    ram_available = query_prometheus('node_memory_MemAvailable_bytes')
    disk_used = query_prometheus('node_filesystem_size_bytes{mountpoint="/"} - node_filesystem_avail_bytes{mountpoint="/"}')
    disk_total = query_prometheus('node_filesystem_size_bytes{mountpoint="/"}')
    disk = query_prometheus('(1 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})) * 100')
    load1 = query_prometheus('node_load1')
    load5 = query_prometheus('node_load5')
    load15 = query_prometheus('node_load15')
    
    cpu_str = f"{cpu:.1f}" if cpu is not None else "N/A"
    load1_str = f"{load1:.2f}" if load1 is not None else "N/A"
    load5_str = f"{load5:.2f}" if load5 is not None else "N/A"
    load15_str = f"{load15:.2f}" if load15 is not None else "N/A"
    ram_used_gb = (ram_used / 1024 / 1024 / 1024) if ram_used is not None else None
    ram_total_gb = (ram_total / 1024 / 1024 / 1024) if ram_total is not None else None
    ram_available_gb = (ram_available / 1024 / 1024 / 1024) if ram_available is not None else None
    ram_used_str = f"{ram_used_gb:.2f}" if ram_used_gb is not None else "N/A"
    ram_total_str = f"{ram_total_gb:.2f}" if ram_total_gb is not None else "N/A"
    ram_available_str = f"{ram_available_gb:.2f}" if ram_available_gb is not None else "N/A"
    disk_used_gb = (disk_used / 1024 / 1024 / 1024) if disk_used is not None else None
    disk_total_gb = (disk_total / 1024 / 1024 / 1024) if disk_total is not None else None
    disk_used_str = f"{disk_used_gb:.2f}" if disk_used_gb is not None else "N/A"
    disk_total_str = f"{disk_total_gb:.2f}" if disk_total_gb is not None else "N/A"
    disk_str = f"{disk:.1f}" if disk is not None else "N/A"
    
    msg = (
        f"📈 *Detailed Metrics (Linux)*\n\n"
        f"🔧 *Процессор*\n"
        f"{get_icon(cpu)} CPU: `{cpu_str}%`\n"
        f"📊 Load 1м: `{load1_str}`\n"
        f"📊 Load 5м: `{load5_str}`\n"
        f"📊 Load 15м: `{load15_str}`\n\n"
        f"💾 *Жадтама (RAM)*\n"
        f"{get_icon(float(ram_used_gb/ram_total_gb*100) if ram_used_gb and ram_total_gb else None)} Пайдаланылған: `{ram_used_str} GB`\n"
        f"✅ Қолжетімді: `{ram_available_str} GB`\n"
        f"📦 Барлығы: `{ram_total_str} GB`\n\n"
        f"💿 *Диск Сақтағыш (Storage)*\n"
        f"{get_icon(disk, 75, 85)} Пайдаланылған: `{disk_used_str} GB`\n"
        f"📦 Барлығы: `{disk_total_str} GB`\n"
        f"{get_icon(disk, 75, 85)} Толу: `{disk_str}%`"
    )
    
    return msg

def get_windows_status():
    """Get Windows status"""
    cpu = query_prometheus('100 - (avg(rate(windows_cpu_time_total{mode="idle"}[2m])) * 100)')
    ram_available = query_prometheus('windows_os_memory_available_bytes')
    ram_total = query_prometheus('windows_cs_physical_memory_bytes')
    
    if ram_available is not None and ram_total is not None:
        ram = ((ram_total - ram_available) / ram_total) * 100
    else:
        ram = None
    
    disk = query_prometheus('100 - ((windows_logical_disk_free_bytes{volume="C:"} / windows_logical_disk_size_bytes{volume="C:"}) * 100)')
    
    cpu_str = f"{cpu:.1f}%" if cpu is not None else "N/A"
    ram_str = f"{ram:.1f}%" if ram is not None else "N/A"
    disk_str = f"{disk:.1f}%" if disk is not None else "N/A"
    
    def get_status(val):
        if val is None: return None
        if val >= 90: return "critical"
        if val >= 70: return "warning"
        return "ok"
    
    cpu_status = get_status(cpu)
    ram_status = get_status(ram)
    disk_status = get_status(disk)
    
    if cpu_status == "ok":
        status_msg = "✅ Сервер қалыпты жұмыс істейді"
    elif cpu_status == "warning" and ram_status == "warning" and disk_status == "warning":
        status_msg = "🟡 Назар аударыңыз"
    elif cpu_status == "critical" or ram_status == "critical" or disk_status == "critical":
        status_msg = "🚨 Сервердің мәселелері бар!"
    else:
        status_msg = "⚠️ Кейбір метрикалар қолжетімсіз"
    
    msg = (
        f"📊 *Server Status (Windows)*\n\n"
        f"{get_icon(cpu)}  CPU:  `{cpu_str}`\n"
        f"{get_icon(ram)}  RAM:  `{ram_str}`\n"
        f"{get_icon(disk, 75, 85)}  Disk: `{disk_str}`\n\n"
        f"{status_msg}"
    )
    
    return msg

def get_windows_metrics():
    """Get detailed Windows metrics"""
    cpu = query_prometheus('100 - (avg(rate(windows_cpu_time_total{mode="idle"}[5m])) * 100)')
    ram_available = query_prometheus('windows_os_memory_available_bytes')
    ram_total = query_prometheus('windows_cs_physical_memory_bytes')
    
    if ram_available is not None and ram_total is not None:
        ram_used = ram_total - ram_available
        ram_used_gb = ram_used / 1024 / 1024 / 1024
        ram_available_gb = ram_available / 1024 / 1024 / 1024
        ram_total_gb = ram_total / 1024 / 1024 / 1024
    else:
        ram_used_gb = ram_available_gb = ram_total_gb = None
    
    disk_free = query_prometheus('windows_logical_disk_free_bytes{volume="C:"}')
    disk_total = query_prometheus('windows_logical_disk_size_bytes{volume="C:"}')
    
    if disk_free is not None and disk_total is not None:
        disk_used = disk_total - disk_free
        disk_used_gb = disk_used / 1024 / 1024 / 1024
        disk_free_gb = disk_free / 1024 / 1024 / 1024
        disk_total_gb = disk_total / 1024 / 1024 / 1024
        disk_percent = ((disk_total - disk_free) / disk_total) * 100
    else:
        disk_used_gb = disk_free_gb = disk_total_gb = disk_percent = None
    
    process_count = query_prometheus('windows_processes')
    
    cpu_str = f"{cpu:.1f}" if cpu is not None else "N/A"
    ram_used_str = f"{ram_used_gb:.2f}" if ram_used_gb is not None else "N/A"
    ram_available_str = f"{ram_available_gb:.2f}" if ram_available_gb is not None else "N/A"
    ram_total_str = f"{ram_total_gb:.2f}" if ram_total_gb is not None else "N/A"
    disk_used_str = f"{disk_used_gb:.2f}" if disk_used_gb is not None else "N/A"
    disk_free_str = f"{disk_free_gb:.2f}" if disk_free_gb is not None else "N/A"
    disk_total_str = f"{disk_total_gb:.2f}" if disk_total_gb is not None else "N/A"
    disk_str = f"{disk_percent:.1f}" if disk_percent is not None else "N/A"
    process_str = f"{int(process_count)}" if process_count is not None else "N/A"
    
    msg = (
        f"📈 *Detailed Metrics (Windows)*\n\n"
        f"🔧 *Процессор*\n"
        f"{get_icon(cpu)} CPU: `{cpu_str}%`\n\n"
        f"💾 *Памяць (RAM)*\n"
        f"{get_icon(float((ram_used_gb/ram_total_gb*100)) if ram_used_gb and ram_total_gb else None)} Пайдаланылған: `{ram_used_str} GB`\n"
        f"✅ Қолжетімді: `{ram_available_str} GB`\n"
        f"📦 Барлығы: `{ram_total_str} GB`\n\n"
        f"💿 *Диск (C:)*\n"
        f"{get_icon(disk_percent, 75, 85)} Пайдаланылған: `{disk_used_str} GB`\n"
        f"✅ Бос: `{disk_free_str} GB`\n"
        f"📦 Барлығы: `{disk_total_str} GB`\n"
        f"{get_icon(disk_percent, 75, 85)} Толу: `{disk_str}%`\n\n"
        f"🔄 *Процессы*\n"
        f"Әрекетті: `{process_str}`"
    )
    
    return msg

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/start"""
    await detect_services()
    
    keyboard = []
    for service_id, service_info in AVAILABLE_SERVICES.items():
        keyboard.append([InlineKeyboardButton(service_info['name'], callback_data=f"select_{service_id}")])
    
    if keyboard:
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text(
            "👋 Қош келдіңіз! Сервер мониторинг ботына!\n\n"
            "🖥️ Мониторинг жасай алатын сервистер:\n",
            reply_markup=reply_markup
        )
    else:
        await update.message.reply_text(
            "❌ Ешқандай сервис табылмады.\n"
            "Әрейтінікі: node_exporter немесе windows_exporter орнатылғанын тексеріңіз."
        )

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка выбора сервиса"""
    query = update.callback_query
    await query.answer()
    
    data_parts = query.data.split('_', 1)
    selected_service = data_parts[1] if len(data_parts) > 1 else 'node_exporter'
    
    user_id = update.effective_user.id
    
    context.user_data['selected_service'] = selected_service
    user_selected_service[user_id] = selected_service
    
    logger.info(f"Callback data: {query.data}")
    logger.info(f"User {user_id} selected: {selected_service}")
    
    service_name = AVAILABLE_SERVICES.get(selected_service, {}).get('name', 'Unknown')
    
    keyboard = [
        [KeyboardButton("📊 Status"), KeyboardButton("📈 Metrics")],
        [KeyboardButton("❤️ Health"), KeyboardButton("❓ Help")]
    ]
    reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
    
    await query.edit_message_text(
        f"✅ Выбран: {service_name}\n\n"
        f"Қолданылатын командалар:\n"
        f"/status — сервер жағдайы\n"
        f"/metrics — толық метрикалар\n"
        f"/health — құндылық тексеру\n"
        f"/help — көмек",
        reply_markup=reply_markup
    )

async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/status"""
    user_id = update.effective_user.id
    logger.info(f"Status request from user {user_id}")
    
    await detect_services()
    
    if not AVAILABLE_SERVICES:
        await update.message.reply_text("❌ Сервис табылмады")
        return
    
    selected_service = context.user_data.get('selected_service') or user_selected_service.get(user_id, 'node_exporter')
    
    logger.info(f"User {user_id} - Selected: {selected_service}")
    
    if selected_service == 'windows_exporter':
        logger.info(f"✅ WINDOWS STATUS")
        msg = get_windows_status()
    else:
        logger.info(f"✅ LINUX STATUS")
        msg = get_linux_status()
    
    await update.message.reply_text(msg, parse_mode="Markdown")

async def metrics(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/metrics"""
    user_id = update.effective_user.id
    logger.info(f"Metrics request from user {user_id}")
    
    await detect_services()
    
    if not AVAILABLE_SERVICES:
        await update.message.reply_text("❌ Сервис табылмады")
        return
    
    selected_service = context.user_data.get('selected_service') or user_selected_service.get(user_id, 'node_exporter')
    
    logger.info(f"User {user_id} - Selected: {selected_service}")
    
    if selected_service == 'windows_exporter':
        logger.info(f"✅ WINDOWS METRICS")
        msg = get_windows_metrics()
    else:
        logger.info(f"✅ LINUX METRICS")
        msg = get_linux_metrics()
    
    await update.message.reply_text(msg, parse_mode="Markdown")

async def health(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/health"""
    logger.info(f"Health: {update.effective_user.id}")
    
    checks = {}
    details = {}
    
    try:
        resp = requests.get(f"{PROMETHEUS_URL}/-/healthy", timeout=5)
        checks["Prometheus"] = "✅" if resp.status_code == 200 else "❌"
        details["Prometheus"] = "Метрикалар жиналуы" if resp.status_code == 200 else "Байланысқа шықты"
    except:
        checks["Prometheus"] = "❌"
        details["Prometheus"] = "Қосыла алмады"
    
    try:
        resp = requests.get(f"http://alertmanager:9093/-/healthy", timeout=5)
        checks["AlertManager"] = "✅" if resp.status_code == 200 else "❌"
        details["AlertManager"] = "Ескертулер жіберілуде" if resp.status_code == 200 else "Өшік"
    except:
        checks["AlertManager"] = "❓"
        details["AlertManager"] = "Қосыла алмады"
    
    try:
        resp = requests.get("http://node_exporter:9100/metrics", timeout=5)
        checks["Node Exporter"] = "✅" if resp.status_code == 200 else "❌"
        details["Node Exporter"] = "Метрикалар түсіндіріліп тұр" if resp.status_code == 200 else "Өшік"
    except:
        checks["Node Exporter"] = "⏸️"
        details["Node Exporter"] = "Бөлінген немесе міндетті емес"
    
    try:
        resp = requests.get(f"{PROMETHEUS_URL}/api/v1/query?query=up", timeout=5)
        checks["Prometheus API"] = "✅" if resp.status_code == 200 else "❌"
        details["Prometheus API"] = "API жұмыс істейді" if resp.status_code == 200 else "API қосыла алмады"
    except:
        checks["Prometheus API"] = "❌"
        details["Prometheus API"] = "Қосыла алмады"
    
    try:
        resp = requests.get(f"http://grafana:3000/api/health", timeout=5)
        checks["Grafana"] = "✅" if resp.status_code == 200 else "❌"
        details["Grafana"] = "Графика жүзегі істейді" if resp.status_code == 200 else "Өшік"
    except:
        checks["Grafana"] = "❌"
        details["Grafana"] = "Қосыла алмады"
    
    msg = "❤️ *Health Check*\n\n"
    for service in checks:
        msg += f"{checks[service]} *{service}*\n   {details[service]}\n\n"
    
    await update.message.reply_text(msg, parse_mode="Markdown")

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/help"""
    await update.message.reply_text(
        "🤖 *Admin Bot* — Сервер мониторинг ботының көмегі\n\n"
        "📋 *Командалар:*\n"
        "`/start`   — қарсы алу\n"
        "`/status`  — сервер жағдайы\n"
        "`/metrics` — толық метрикалар\n"
        "`/health`  — барлық сервистердің құндылығы\n"
        "`/help`    — бұл көмек\n\n"
        "💡 *Ескерту:*\n"
        "• Алерттар автоматты түрде Telegram-ға жіберіледі\n"
        "• Grafana: http://localhost:3000\n"
        "• Prometheus: http://localhost:9090",
        parse_mode="Markdown"
    )

async def handle_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка нажатия кнопок"""
    text = update.message.text
    
    if text == "📊 Status":
        await status(update, context)
    elif text == "📈 Metrics":
        await metrics(update, context)
    elif text == "❤️ Health":
        await health(update, context)
    elif text == "❓ Help":
        await help_cmd(update, context)

bot_app = None

async def send_telegram_message(chat_id: str, text: str):
    """Отправить сообщение в Telegram"""
    try:
        if bot_app:
            await bot_app.bot.send_message(chat_id=chat_id, text=text)
            logger.info(f"Alert message sent to {chat_id}")
        else:
            logger.error("Bot app not initialized")
    except Exception as e:
        logger.error(f"Failed to send alert message: {e}")

@flask_app.route('/alerts', methods=['POST'])
def receive_alert():
    """Receive alerts from AlertManager"""
    try:
        data = request.json
        logger.info(f"Received alert: {json.dumps(data, indent=2)}")
        
        if not TELEGRAM_CHAT_ID:
            logger.warning("TELEGRAM_CHAT_ID not set")
            return {"status": "error", "message": "TELEGRAM_CHAT_ID not configured"}, 400
        
        alerts = data.get('alerts', [])
        
        for alert in alerts:
            labels = alert.get('labels', {})
            annotations = alert.get('annotations', {})
            
            alert_name = labels.get('alertname', 'Unknown Alert')
            severity = labels.get('severity', 'unknown')
            description = annotations.get('description', '')
            
            timestamp = datetime.now().strftime("%H:%M:%S")
            
            # Определяем иконку в зависимости от severity
            if severity == 'critical':
                severity_icon = "🚨"
            elif severity == 'warning':
                severity_icon = "⚠️"
            else:
                severity_icon = "ℹ️"
            
            # Определяем адрес сервера по метрикам из Prometheus
            # Проверяем по labels - есть ли указание на тип сервера
            server_addr = "node_exporter:9100"  # По умолчанию Linux
            
            # Если в labels есть instance, используем его
            if 'instance' in labels:
                instance = labels['instance']
                if '9182' in instance or 'windows' in instance.lower():
                    server_addr = "windows_exporter:9182"
                else:
                    server_addr = instance
            # Иначе проверяем по имени алерта или компоненту
            elif 'windows' in alert_name.lower():
                server_addr = "windows_exporter:9182"
            
            # Форматируем сообщение
            message = (
                f"{severity_icon} СЕРВЕР ЕСКЕРТУІ\n"
                f"🖥 Сервер: {server_addr}\n"
                f"📊 Алерт түрі: {alert_name}\n"
                f"⏰ Уақыты: {timestamp}\n"
                f"⚠️ Күйі: {severity.upper()}\n"
                f"ℹ️ {description}\n"
                f"🔧 Ұсыныс: Сервердің жағдайын тексеріңіз."
            )
            
            try:
                if bot_app and bot_app.bot:
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    loop.run_until_complete(
                        send_telegram_message(TELEGRAM_CHAT_ID, message)
                    )
                    loop.close()
                    logger.info(f"Alert {alert_name} sent successfully")
            except Exception as e:
                logger.error(f"Failed to send alert to Telegram: {e}")
        
        return {"status": "success"}, 200
    
    except Exception as e:
        logger.error(f"Error processing alert: {e}")
        return {"status": "error", "message": str(e)}, 500

@flask_app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return {"status": "ok"}, 200

def run_flask():
    """Run Flask app in a separate thread"""
    flask_app.run(host='0.0.0.0', port=5000, debug=False, use_reloader=False)

if __name__ == "__main__":
    if TELEGRAM_TOKEN == "YOUR_BOT_TOKEN":
        print("❌ TELEGRAM_TOKEN орнатылмаған!")
        exit(1)
    
    if not TELEGRAM_CHAT_ID:
        print("⚠️  TELEGRAM_CHAT_ID орнатылмаған! Alerts не болады.")
    
    logger.info(f"🤖 Admin Bot іске қосылды...")
    logger.info(f"📩 Telegram Chat ID: {TELEGRAM_CHAT_ID}")
    
    bot_app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    
    bot_app.add_handler(CommandHandler("start", start))
    bot_app.add_handler(CommandHandler("status", status))
    bot_app.add_handler(CommandHandler("metrics", metrics))
    bot_app.add_handler(CommandHandler("health", health))
    bot_app.add_handler(CommandHandler("help", help_cmd))
    bot_app.add_handler(CallbackQueryHandler(button_callback))
    bot_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_button))
    
    flask_thread = Thread(target=run_flask, daemon=True)
    flask_thread.start()
    logger.info("✅ Flask сервер іске қосылды на порту 5000")
    
    logger.info("✅ Бот дайын. Polling режимінде іске қосылды...")
    bot_app.run_polling()