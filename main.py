import os
import logging
import asyncio
from datetime import datetime, timedelta
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, ContextTypes, MessageHandler, filters,
    ConversationHandler, CallbackQueryHandler
)
from flowise import Flowise, PredictionData
from models import SessionLocal, User, FlightSearch
from flight_monitor import FlightMonitor

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

global flowiseClient
global chatflowId
flight_monitor = FlightMonitor()

# Conversation states
SET_DEPARTURE, SET_ARRIVAL, SET_DATE, SET_RETURN_DATE, SET_PRICE, SET_AIRLINES, CONFIRM_SEARCH = range(7)

# Temporary storage for flight search setup
user_search_data = {}


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send a message when the command /start is issued."""
    user = update.effective_user
    telegram_id = str(user.id)

    # Save or update user in database
    db = SessionLocal()
    try:
        db_user = db.query(User).filter(User.telegram_id == telegram_id).first()
        if not db_user:
            db_user = User(telegram_id=telegram_id, username=user.username)
            db.add(db_user)
            db.commit()
    finally:
        db.close()

    keyboard = [
        [InlineKeyboardButton("➕ Создать поиск", callback_data="new_search")],
        [InlineKeyboardButton("📋 Мои поиски", callback_data="list_searches")],
        [InlineKeyboardButton("🎫 Найденные билеты", callback_data="found_flights")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(
        f"Привет, {user.mention_markdown_v2()}! 👋\n\n"
        "Это бот для поиска дешёвых билетов на Ryanair и Wizz Air.\n"
        "Выбери действие:",
        reply_markup=reply_markup,
        parse_mode="MarkdownV2"
    )


async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle button presses."""
    query = update.callback_query
    await query.answer()

    telegram_id = str(query.from_user.id)

    if query.data == "new_search":
        return await start_new_search(query, context, telegram_id)
    elif query.data == "list_searches":
        return await show_searches(query, telegram_id)
    elif query.data == "found_flights":
        return await show_found_flights(query, telegram_id)


async def start_new_search(query, context: ContextTypes.DEFAULT_TYPE, telegram_id: str) -> int:
    """Start new flight search conversation."""
    user_search_data[telegram_id] = {}
    await query.edit_message_text(
        "Из какого города летим? (код аэропорта, например: WAW, LHR, CDG)"
    )
    return SET_DEPARTURE


async def handle_departure(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle departure city input."""
    telegram_id = str(update.message.from_user.id)
    user_search_data[telegram_id]["departure_code"] = update.message.text.upper()
    user_search_data[telegram_id]["departure_city"] = update.message.text

    await update.message.reply_text(
        "В какой город летим? (код аэропорта, например: CDG, BCN, MAD)"
    )
    return SET_ARRIVAL


async def handle_arrival(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle arrival city input."""
    telegram_id = str(update.message.from_user.id)
    user_search_data[telegram_id]["arrival_code"] = update.message.text.upper()
    user_search_data[telegram_id]["arrival_city"] = update.message.text

    await update.message.reply_text(
        "Когда вылет? (формат: YYYY-MM-DD, например: 2025-03-15)"
    )
    return SET_DATE


async def handle_outbound_date(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle outbound date input."""
    telegram_id = str(update.message.from_user.id)
    user_search_data[telegram_id]["outbound_date"] = update.message.text

    keyboard = [
        [InlineKeyboardButton("Только туда", callback_data="one_way")],
        [InlineKeyboardButton("Туда-обратно", callback_data="return_flight")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(
        "Это односторонний билет или туда-обратно?",
        reply_markup=reply_markup
    )
    return SET_RETURN_DATE


async def handle_flight_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle flight type selection."""
    query = update.callback_query
    await query.answer()

    telegram_id = str(query.from_user.id)

    if query.data == "one_way":
        user_search_data[telegram_id]["return_date"] = None
        await query.edit_message_text(
            "Максимальная цена за билет? (в EUR, например: 150)"
        )
        return SET_PRICE
    else:
        await query.edit_message_text(
            "Дата возврата? (формат: YYYY-MM-DD, например: 2025-03-22)"
        )
        return SET_RETURN_DATE


async def handle_return_date(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle return date input."""
    telegram_id = str(update.message.from_user.id)
    user_search_data[telegram_id]["return_date"] = update.message.text

    await update.message.reply_text(
        "Максимальная цена за билет? (в EUR, например: 150)"
    )
    return SET_PRICE


async def handle_price(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle price input."""
    telegram_id = str(update.message.from_user.id)
    try:
        user_search_data[telegram_id]["max_price"] = float(update.message.text)
    except ValueError:
        await update.message.reply_text("Пожалуйста, введите корректную цену")
        return SET_PRICE

    keyboard = [
        [InlineKeyboardButton("Ryanair", callback_data="ryanair")],
        [InlineKeyboardButton("Wizz Air", callback_data="wizz_air")],
        [InlineKeyboardButton("Оба", callback_data="both")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(
        "Какие авиакомпании проверять?",
        reply_markup=reply_markup
    )
    return SET_AIRLINES


async def handle_airlines(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle airline selection."""
    query = update.callback_query
    await query.answer()

    telegram_id = str(query.from_user.id)

    if query.data == "ryanair":
        user_search_data[telegram_id]["airlines"] = "ryanair"
    elif query.data == "wizz_air":
        user_search_data[telegram_id]["airlines"] = "wizz_air"
    else:
        user_search_data[telegram_id]["airlines"] = "ryanair,wizz_air"

    # Show confirmation
    data = user_search_data[telegram_id]
    confirmation_text = (
        f"✈️ Проверяем поиск:\n\n"
        f"📍 Из: {data['departure_city']} ({data['departure_code']})\n"
        f"📍 В: {data['arrival_city']} ({data['arrival_code']})\n"
        f"📅 Вылет: {data['outbound_date']}\n"
    )

    if data.get("return_date"):
        confirmation_text += f"📅 Возврат: {data['return_date']}\n"
    else:
        confirmation_text += "📅 Тип: Только туда\n"

    confirmation_text += f"💰 Макс. цена: {data['max_price']} EUR\n"
    confirmation_text += f"🚀 Авиакомпании: {data['airlines'].replace(',', ', ').title()}\n"

    keyboard = [
        [InlineKeyboardButton("✅ Сохранить", callback_data="confirm_search")],
        [InlineKeyboardButton("❌ Отмена", callback_data="cancel_search")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await query.edit_message_text(
        confirmation_text,
        reply_markup=reply_markup
    )
    return CONFIRM_SEARCH


async def confirm_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Confirm and save the search."""
    query = update.callback_query
    await query.answer()

    telegram_id = str(query.from_user.id)

    if query.data == "cancel_search":
        if telegram_id in user_search_data:
            del user_search_data[telegram_id]
        await query.edit_message_text("Поиск отменён.")
        return -1

    # Save search to database
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.telegram_id == telegram_id).first()
        if user:
            data = user_search_data[telegram_id]
            search = FlightSearch(
                user_id=user.id,
                departure_city=data["departure_city"],
                departure_code=data["departure_code"],
                arrival_city=data["arrival_city"],
                arrival_code=data["arrival_code"],
                outbound_date=data["outbound_date"],
                return_date=data.get("return_date"),
                max_price=data["max_price"],
                airlines=data["airlines"],
            )
            db.add(search)
            db.commit()

            await query.edit_message_text(
                "✅ Поиск сохранён!\n"
                "Начинаем мониторинг дешёвых билетов. "
                "Когда найдём билеты дешевле установленной цены, "
                "ты получишь уведомление!"
            )
    finally:
        db.close()

    return -1


async def show_searches(query, telegram_id: str) -> None:
    """Show user's active searches."""
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.telegram_id == telegram_id).first()
        if not user:
            await query.edit_message_text("Пользователь не найден.")
            return

        searches = db.query(FlightSearch).filter(
            FlightSearch.user_id == user.id,
            FlightSearch.is_active == True
        ).all()

        if not searches:
            await query.edit_message_text(
                "У тебя нет активных поисков.\n"
                "/new_search - создать новый поиск"
            )
            return

        text = "📋 Твои активные поиски:\n\n"
        for search in searches:
            text += (
                f"🔍 {search.departure_code} → {search.arrival_code}\n"
                f"   {search.outbound_date} | Макс. цена: {search.max_price} EUR\n\n"
            )

        await query.edit_message_text(text)
    finally:
        db.close()


async def show_found_flights(query, telegram_id: str) -> None:
    """Show found cheap flights."""
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.telegram_id == telegram_id).first()
        if not user:
            await query.edit_message_text("Пользователь не найден.")
            return

        from models import FoundFlight
        flights = db.query(FoundFlight).filter(
            FoundFlight.user_id == user.id,
            FoundFlight.notified == False
        ).all()

        if not flights:
            await query.edit_message_text("Дешёвых билетов пока не найдено.")
            return

        text = "🎫 Найденные дешёвые билеты:\n\n"
        for flight in flights:
            text += (
                f"✈️ {flight.airline}\n"
                f"   {flight.departure_code} → {flight.arrival_code}\n"
                f"   {flight.departure_time} - {flight.arrival_time}\n"
                f"   💰 {flight.price} {flight.currency}\n"
                f"   [Забронировать]({flight.booking_url})\n\n"
            )

        await query.edit_message_text(text, parse_mode="Markdown")
    finally:
        db.close()


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle a message."""
    telegram_id = str(update.message.from_user.id)

    # Check if in flight search conversation
    if telegram_id in user_search_data:
        # Handle based on current state
        # This would be handled by the conversation handler
        return

    # Original Flowise integration
    session_id = update.message.from_user.id
    response = flowiseClient.create_prediction(
        PredictionData(
            question=update.message.text,
            chatflowId=chatflowId,
            streaming=False,
            chatId=session_id
        )
    )
    response_text = ""
    for item in response:
        response_text += item["text"]

    await update.message.reply_text(response_text)


async def monitor_flights(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Periodic task to monitor flights."""
    try:
        logger.info("Starting flight monitoring...")
        new_flights = await flight_monitor.monitor_searches()

        for user_id, flights_data in new_flights.items():
            user = context.bot_data.get("users", {}).get(user_id)
            if not user:
                continue

            db = SessionLocal()
            try:
                user_obj = db.query(User).filter(User.id == user_id).first()
                if not user_obj:
                    continue

                telegram_id = user_obj.telegram_id

                for flight_info in flights_data:
                    flight = flight_info["flight"]
                    search = flight_info["search"]

                    message = (
                        f"🎉 Найден дешёвый билет!\n\n"
                        f"✈️ {flight.airline}\n"
                        f"{search.departure_code} → {search.arrival_code}\n"
                        f"📅 {flight.departure_time} - {flight.arrival_time}\n"
                        f"💰 {flight.price} {flight.currency}\n"
                        f"[Забронировать]({flight.booking_url})"
                    )

                    try:
                        await context.bot.send_message(
                            chat_id=telegram_id,
                            text=message,
                            parse_mode="Markdown"
                        )
                        flight.notified = True
                        flight.notified_at = datetime.utcnow()
                    except Exception as e:
                        logger.error(f"Error sending message to {telegram_id}: {e}")

                db.commit()
            finally:
                db.close()

        logger.info("Flight monitoring completed.")
    except Exception as e:
        logger.error(f"Error in monitor_flights: {e}")


if __name__ == "__main__":
    load_dotenv()

    # Setup Flowise client
    FLOWISE_API_KEY = os.getenv("FLOWISE_API_KEY")
    FLOWISE_API_URL = os.getenv("FLOWISE_API_URL")
    chatflowId = os.getenv("FLOWISE_CHATFLOW_ID")

    if FLOWISE_API_KEY and FLOWISE_API_URL and chatflowId:
        flowiseClient = Flowise(base_url=FLOWISE_API_URL, api_key=FLOWISE_API_KEY)
    else:
        logger.warning("Flowise configuration not found, chat features disabled")
        flowiseClient = None

    # Setup Telegram bot
    TELEGRAM_API_KEY = os.getenv("TELEGRAM_API_KEY")
    if not TELEGRAM_API_KEY:
        raise ValueError("TELEGRAM_API_KEY not found in environment variables")

    application = Application.builder().token(TELEGRAM_API_KEY).build()

    # Add handlers
    application.add_handler(CommandHandler("start", start))

    # Flight search conversation
    conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(start_new_search, pattern="^new_search$")],
        states={
            SET_DEPARTURE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_departure)],
            SET_ARRIVAL: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_arrival)],
            SET_DATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_outbound_date)],
            SET_RETURN_DATE: [
                CallbackQueryHandler(handle_flight_type, pattern="^(one_way|return_flight)$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_return_date),
            ],
            SET_PRICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_price)],
            SET_AIRLINES: [CallbackQueryHandler(handle_airlines, pattern="^(ryanair|wizz_air|both)$")],
            CONFIRM_SEARCH: [CallbackQueryHandler(confirm_search, pattern="^(confirm_search|cancel_search)$")],
        },
        fallbacks=[],
    )

    application.add_handler(conv_handler)
    application.add_handler(CallbackQueryHandler(button_callback, pattern="^(list_searches|found_flights)$"))

    if flowiseClient:
        application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # Add periodic flight monitoring
    job_queue = application.job_queue
    job_queue.run_repeating(monitor_flights, interval=900, first=60)  # Every 15 minutes

    # Run the bot
    application.run_polling()
