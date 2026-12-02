import asyncio
import logging
import html
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove,
)

# -------------------- CONFIG --------------------
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))  # Telegram ID администратора
DB_PATH = Path(__file__).with_name("loveroulette.db")

if not BOT_TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN. Добавьте токен в переменные окружения BotHost.")

logging.basicConfig(level=logging.INFO)
bot = Bot(BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())


# -------------------- DATABASE --------------------
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            tg_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            age INTEGER NOT NULL DEFAULT 0,
            gender TEXT NOT NULL DEFAULT '',
            city TEXT NOT NULL DEFAULT '',
            about TEXT NOT NULL DEFAULT '',
            photo_id TEXT NOT NULL DEFAULT '',
            looking_for TEXT NOT NULL DEFAULT '',
            vip_until TEXT,
            active_chat INTEGER,
            banned INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS likes (
            from_id INTEGER NOT NULL,
            to_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (from_id, to_id)
        );
        CREATE TABLE IF NOT EXISTS skips (
            from_id INTEGER NOT NULL,
            to_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (from_id, to_id)
        );
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_id INTEGER NOT NULL,
            to_id INTEGER NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """)


def get_user(uid):
    with db() as con:
        return con.execute("SELECT * FROM users WHERE tg_id=?", (uid,)).fetchone()


def save_field(uid, field, value):
    allowed = {"name", "age", "gender", "city", "about", "photo_id", "looking_for"}
    if field not in allowed:
        return
    with db() as con:
        con.execute(f"UPDATE users SET {field}=? WHERE tg_id=?", (value, uid))


def is_vip(user):
    if not user or not user["vip_until"]:
        return False
    try:
        return datetime.fromisoformat(user["vip_until"]) > datetime.now(timezone.utc)
    except ValueError:
        return False


def profile_ready(user):
    return bool(user and user["name"] and user["age"] >= 18 and user["gender"]
                and user["city"] and user["photo_id"] and user["looking_for"])


def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🎲 Найти собеседника")],
            [KeyboardButton(text="❤️ Мои симпатии"), KeyboardButton(text="👤 Моя анкета")],
            [KeyboardButton(text="💎 VIP"), KeyboardButton(text="ℹ️ Помощь")],
        ],
        resize_keyboard=True
    )


def gender_kb(prefix):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Мужской", callback_data=f"{prefix}:M"),
        InlineKeyboardButton(text="Женский", callback_data=f"{prefix}:F"),
    ]])


def profile_caption(user):
    about = user["about"] or "Пока ничего не рассказал(а) о себе."
    return (
        f"💜 <b>{html.escape(user['name'])}, {user['age']}</b>\n"
        f"📍 {html.escape(user['city'])}\n\n"
        f"{html.escape(about)}"
    )


async def send_profile(target_chat, user, keyboard=None):
    await bot.send_photo(
        target_chat, user["photo_id"],
        caption=profile_caption(user),
        reply_markup=keyboard,
        parse_mode="HTML"
    )


def candidate_keyboard(uid):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="❤️ Нравится", callback_data=f"like:{uid}"),
            InlineKeyboardButton(text="➡️ Следующий", callback_data=f"skip:{uid}"),
        ],
        [InlineKeyboardButton(text="💎 Написать (VIP)", callback_data=f"write:{uid}")],
        [InlineKeyboardButton(text="🚨 Пожаловаться", callback_data=f"report:{uid}")]
    ])


def chat_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="⛔ Завершить общение")]],
        resize_keyboard=True
    )


class Registration(StatesGroup):
    name = State()
    age = State()
    gender = State()
    city = State()
    about = State()
    photo = State()
    looking_for = State()


class EditProfile(StatesGroup):
    about = State()


# -------------------- REGISTRATION --------------------
@dp.message(CommandStart())
async def start(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as con:
        con.execute(
            "INSERT OR IGNORE INTO users(tg_id, created_at) VALUES(?, ?)",
            (uid, datetime.now(timezone.utc).isoformat())
        )
    user = get_user(uid)
    if user and user["banned"]:
        await message.answer("Ваш доступ к боту ограничен.")
        return
    if profile_ready(user):
        await message.answer(
            f"С возвращением, {html.escape(user['name'])}! 💜",
            reply_markup=main_menu(), parse_mode="HTML"
        )
    else:
        await message.answer(
            "Привет! Это LoveRoulette 💜\n\n"
            "Здесь можно знакомиться через случайный подбор собеседников.\n"
            "Сервис предназначен только для пользователей 18+.\n\n"
            "Давай создадим твою анкету. Как тебя называть?",
            reply_markup=ReplyKeyboardRemove()
        )
        await state.set_state(Registration.name)


@dp.message(Registration.name)
async def reg_name(message: types.Message, state: FSMContext):
    name = (message.text or "").strip()
    if not 2 <= len(name) <= 30:
        await message.answer("Имя должно быть от 2 до 30 символов. Попробуй ещё раз.")
        return
    save_field(message.from_user.id, "name", name)
    await message.answer("Сколько тебе лет? (18+)")
    await state.set_state(Registration.age)


@dp.message(Registration.age)
async def reg_age(message: types.Message, state: FSMContext):
    try:
        age = int((message.text or "").strip())
    except ValueError:
        await message.answer("Введи возраст числом.")
        return
    if not 18 <= age <= 99:
        await message.answer("Регистрация доступна только с 18 лет. Введи возраст от 18 до 99.")
        return
    save_field(message.from_user.id, "age", age)
    await message.answer("Укажи свой пол:", reply_markup=gender_kb("gender"))


@dp.callback_query(F.data.startswith("gender:"))
async def reg_gender(callback: types.CallbackQuery, state: FSMContext):
    if await state.get_state() != Registration.age.state:
        # callback может прийти после перезапуска; продолжаем только незавершённую регистрацию
        user = get_user(callback.from_user.id)
        if profile_ready(user):
            await callback.answer("Анкета уже создана.")
            return
    save_field(callback.from_user.id, "gender", callback.data.split(":")[1])
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer("Из какого ты города?")
    await state.set_state(Registration.city)
    await callback.answer()


@dp.message(Registration.city)
async def reg_city(message: types.Message, state: FSMContext):
    city = (message.text or "").strip()
    if not 2 <= len(city) <= 50:
        await message.answer("Напиши название города (2–50 символов).")
        return
    save_field(message.from_user.id, "city", city)
    await message.answer("Расскажи немного о себе. Можно написать «Без описания».")
    await state.set_state(Registration.about)


@dp.message(Registration.about)
async def reg_about(message: types.Message, state: FSMContext):
    about = (message.text or "").strip()
    if len(about) > 400:
        await message.answer("Описание слишком длинное. Максимум 400 символов.")
        return
    save_field(message.from_user.id, "about", "" if about.lower() == "без описания" else about)
    await message.answer("Теперь отправь свою фотографию (именно фото, не файл).")
    await state.set_state(Registration.photo)


@dp.message(Registration.photo, F.photo)
async def reg_photo(message: types.Message, state: FSMContext):
    save_field(message.from_user.id, "photo_id", message.photo[-1].file_id)
    await message.answer("Кого хочешь встречать?", reply_markup=gender_kb("looking"))
    await state.set_state(Registration.looking_for)


@dp.message(Registration.photo)
async def reg_photo_wrong(message: types.Message):
    await message.answer("Пожалуйста, отправь фотографию как фото Telegram.")


@dp.callback_query(F.data.startswith("looking:"))
async def reg_looking(callback: types.CallbackQuery, state: FSMContext):
    if await state.get_state() != Registration.looking_for.state:
        await callback.answer("Сначала закончи создание анкеты.", show_alert=True)
        return
    save_field(callback.from_user.id, "looking_for", callback.data.split(":")[1])
    await state.clear()
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer("🎉 Анкета готова! Добро пожаловать.", reply_markup=main_menu())
    await callback.answer()


# -------------------- DISCOVERY / LIKES --------------------
@dp.message(F.text == "🎲 Найти собеседника")
async def find_person(message: types.Message):
    user = get_user(message.from_user.id)
    if not profile_ready(user):
        await message.answer("Сначала создай анкету командой /start.")
        return
    if user["banned"]:
        return
    if user["active_chat"]:
        await message.answer("Сначала заверши текущее общение.")
        return

    with db() as con:
        candidate = con.execute("""
            SELECT u.* FROM users u
            WHERE u.tg_id != ?
              AND u.banned = 0
              AND u.age >= 18
              AND u.photo_id != ''
              AND u.gender = ?
              AND u.looking_for = ?
              AND NOT EXISTS (SELECT 1 FROM skips s WHERE s.from_id=? AND s.to_id=u.tg_id)
              AND NOT EXISTS (SELECT 1 FROM likes l WHERE l.from_id=? AND l.to_id=u.tg_id)
            ORDER BY RANDOM() LIMIT 1
        """, (message.from_user.id, user["looking_for"], user["gender"],
              message.from_user.id, message.from_user.id)).fetchone()

    if not candidate:
        await message.answer("Пока подходящих анкет не нашлось. Попробуй немного позже 💜")
        return
    await send_profile(message.chat.id, candidate, candidate_keyboard(candidate["tg_id"]))


@dp.callback_query(F.data.startswith("skip:"))
async def skip_person(callback: types.CallbackQuery):
    target = int(callback.data.split(":")[1])
    with db() as con:
        con.execute("INSERT OR IGNORE INTO skips VALUES(?,?,?)",
                    (callback.from_user.id, target, datetime.now(timezone.utc).isoformat()))
    await callback.message.delete()
    await callback.answer("Ищем следующего…")
    user = get_user(callback.from_user.id)
    if not profile_ready(user):
        return
    with db() as con:
        candidate = con.execute("""
            SELECT u.* FROM users u
            WHERE u.tg_id != ? AND u.banned=0 AND u.age>=18 AND u.photo_id!=''
              AND u.gender=? AND u.looking_for=?
              AND NOT EXISTS (SELECT 1 FROM skips s WHERE s.from_id=? AND s.to_id=u.tg_id)
              AND NOT EXISTS (SELECT 1 FROM likes l WHERE l.from_id=? AND l.to_id=u.tg_id)
            ORDER BY RANDOM() LIMIT 1
        """, (callback.from_user.id, user["looking_for"], user["gender"],
              callback.from_user.id, callback.from_user.id)).fetchone()
    if candidate:
        await send_profile(callback.message.chat.id, candidate, candidate_keyboard(candidate["tg_id"]))
    else:
        await bot.send_message(callback.from_user.id, "Пока больше нет подходящих анкет. Загляни позже 💜")


@dp.callback_query(F.data.startswith("like:"))
async def like_person(callback: types.CallbackQuery):
    target = int(callback.data.split(":")[1])
    uid = callback.from_user.id
    if target == uid:
        await callback.answer("Нельзя поставить лайк себе.")
        return
    with db() as con:
        con.execute("INSERT OR IGNORE INTO likes VALUES(?,?,?)",
                    (uid, target, datetime.now(timezone.utc).isoformat()))
        reciprocal = con.execute(
            "SELECT 1 FROM likes WHERE from_id=? AND to_id=?", (target, uid)
        ).fetchone()
    await callback.message.delete()
    await callback.answer("Лайк отправлен ❤️")
    if reciprocal:
        await bot.send_message(uid, "💞 У вас взаимная симпатия! Вы понравились друг другу.")
        await bot.send_message(target, "💞 У вас взаимная симпатия! Вы понравились друг другу.")
    else:
        try:
            await bot.send_message(target, "❤️ Кто-то поставил тебе лайк! Загляни в «Мои симпатии».")
        except Exception:
            logging.exception("Не удалось отправить уведомление о лайке")


@dp.message(F.text == "❤️ Мои симпатии")
async def my_likes(message: types.Message):
    uid = message.from_user.id
    with db() as con:
        rows = con.execute("""
            SELECT u.* FROM likes l JOIN users u ON u.tg_id=l.from_id
            WHERE l.to_id=? AND u.banned=0 ORDER BY l.created_at DESC LIMIT 20
        """, (uid,)).fetchall()
    if not rows:
        await message.answer("Пока новых симпатий нет. Не расстраивайся — они обязательно появятся 💜")
        return
    await message.answer(f"Тебе поставили лайк: {len(rows)} (показываю до 20 последних).")
    for person in rows:
        vip = is_vip(get_user(uid))
        can_write = vip or True  # Входящий лайк даёт право написать бесплатно.
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="💬 Написать", callback_data=f"write:{person['tg_id']}")
        ]])
        await send_profile(message.chat.id, person, kb if can_write else None)


# -------------------- CHAT RELAY --------------------
async def start_chat(user_id, target_id):
    user = get_user(user_id)
    target = get_user(target_id)
    if not user or not target or target["banned"] or not profile_ready(target):
        return False, "Пользователь недоступен."
    if user["active_chat"] or target["active_chat"]:
        return False, "Один из пользователей уже общается. Попробуй позже."
    with db() as con:
        con.execute("UPDATE users SET active_chat=? WHERE tg_id=?", (target_id, user_id))
        con.execute("UPDATE users SET active_chat=? WHERE tg_id=?", (user_id, target_id))
    await bot.send_message(user_id, "💬 Общение началось! Отправляй сообщения сюда. Они будут пересылаться собеседнику.", reply_markup=chat_keyboard())
    await bot.send_message(target_id, "💬 С тобой хотят пообщаться! Можешь отвечать прямо сюда.", reply_markup=chat_keyboard())
    return True, "Чат открыт."


@dp.callback_query(F.data.startswith("write:"))
async def write_to_person(callback: types.CallbackQuery):
    target = int(callback.data.split(":")[1])
    uid = callback.from_user.id
    user = get_user(uid)
    liked_me = False
    with db() as con:
        liked_me = con.execute("SELECT 1 FROM likes WHERE from_id=? AND to_id=?", (target, uid)).fetchone() is not None
    if not liked_me and not is_vip(user):
        await callback.answer("Бесплатно можно писать тем, кто поставил тебе лайк.", show_alert=True)
        return
    ok, msg = await start_chat(uid, target)
    await callback.answer(msg, show_alert=not ok)


@dp.callback_query(F.data.startswith("report:"))
async def report_person(callback: types.CallbackQuery):
    target = int(callback.data.split(":")[1])
    with db() as con:
        con.execute("INSERT INTO reports(from_id,to_id,reason,created_at) VALUES(?,?,?,?)",
                    (callback.from_user.id, target, "Жалоба из случайного просмотра",
                     datetime.now(timezone.utc).isoformat()))
    await callback.answer("Жалоба отправлена администрации. Спасибо.", show_alert=True)
    if ADMIN_ID:
        await bot.send_message(ADMIN_ID, f"🚨 Жалоба: пользователь {callback.from_user.id} пожаловался на {target}.")


@dp.message(F.text == "⛔ Завершить общение")
async def stop_chat(message: types.Message):
    uid = message.from_user.id
    user = get_user(uid)
    if not user or not user["active_chat"]:
        await message.answer("Сейчас у тебя нет активного чата.", reply_markup=main_menu())
        return
    target = user["active_chat"]
    with db() as con:
        con.execute("UPDATE users SET active_chat=NULL WHERE tg_id IN (?,?)", (uid, target))
    await message.answer("Общение завершено.", reply_markup=main_menu())
    try:
        await bot.send_message(target, "Собеседник завершил общение.", reply_markup=main_menu())
    except Exception:
        pass


@dp.message()
async def relay_or_help(message: types.Message):
    uid = message.from_user.id
    user = get_user(uid)
    if user and user["active_chat"]:
        target = user["active_chat"]
        try:
            await bot.copy_message(target, message.chat.id, message.message_id)
        except Exception:
            await message.answer("Не удалось доставить сообщение. Возможно, собеседник заблокировал бота.")
        return
    if message.text and message.text.startswith("/"):
        return
    await message.answer("Выбери действие в меню 👇", reply_markup=main_menu())


# -------------------- PROFILE / VIP / ADMIN --------------------
@dp.message(F.text == "👤 Моя анкета")
async def my_profile(message: types.Message):
    user = get_user(message.from_user.id)
    if not profile_ready(user):
        await message.answer("Анкета ещё не заполнена. Напиши /start.")
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Изменить описание", callback_data="edit_about")],
        [InlineKeyboardButton(text="Изменить, кого ищу", callback_data="edit_search")],
    ])
    await send_profile(message.chat.id, user, kb)


@dp.callback_query(F.data == "edit_about")
async def edit_about(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.answer("Напиши новое описание (до 400 символов).")
    await state.set_state(EditProfile.about)
    await callback.answer()


@dp.message(EditProfile.about)
async def save_about(message: types.Message, state: FSMContext):
    about = (message.text or "").strip()
    if len(about) > 400:
        await message.answer("Максимум 400 символов.")
        return
    save_field(message.from_user.id, "about", about)
    await state.clear()
    await message.answer("Описание обновлено.", reply_markup=main_menu())


@dp.callback_query(F.data == "edit_search")
async def edit_search(callback: types.CallbackQuery):
    await callback.message.answer("Кого хочешь встречать?", reply_markup=gender_kb("newlooking"))
    await callback.answer()


@dp.callback_query(F.data.startswith("newlooking:"))
async def new_looking(callback: types.CallbackQuery):
    save_field(callback.from_user.id, "looking_for", callback.data.split(":")[1])
    await callback.answer("Настройки поиска обновлены.")
    await callback.message.answer("Готово! Настройки поиска изменены.")


@dp.message(F.text == "💎 VIP")
async def vip_info(message: types.Message):
    user = get_user(message.from_user.id)
    if is_vip(user):
        await message.answer(f"💎 У тебя активен VIP до {user['vip_until']}.")
    else:
        await message.answer(
            "💎 <b>VIP LoveRoulette</b>\n\n"
            "• Можно первым написать любому пользователю\n"
            "• Бесплатная версия позволяет писать тем, кто поставил тебе лайк\n\n"
            "Оплата пока не подключена — на этапе тестирования VIP можно выдать через администратора.",
            parse_mode="HTML"
        )


@dp.message(F.text == "ℹ️ Помощь")
async def help_message(message: types.Message):
    await message.answer(
        "Как пользоваться LoveRoulette:\n"
        "1. Создай анкету с фотографией.\n"
        "2. Выбери, кого хочешь встречать.\n"
        "3. Ищи случайных собеседников и ставь лайки.\n"
        "4. Бесплатно можно написать тем, кто лайкнул тебя.\n"
        "5. VIP позволит первым писать любому пользователю.\n\n"
        "Общение доступно только пользователям 18+. Не отправляй личные данные незнакомцам."
    )


@dp.message(Command("id"))
async def show_id(message: types.Message):
    await message.answer(f"Твой Telegram ID: <code>{message.from_user.id}</code>", parse_mode="HTML")


@dp.message(Command("stats"))
async def admin_stats(message: types.Message):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    with db() as con:
        total = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        active = con.execute("SELECT COUNT(*) FROM users WHERE active_chat IS NOT NULL").fetchone()[0]
        likes = con.execute("SELECT COUNT(*) FROM likes").fetchone()[0]
        reports = con.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
        vip = sum(1 for row in con.execute("SELECT * FROM users").fetchall() if is_vip(row))
    await message.answer(
        f"📊 Статистика LoveRoulette\n\n"
        f"Пользователей: {total}\n"
        f"Активных участников чатов: {active}\n"
        f"Лайков: {likes}\n"
        f"VIP: {vip}\n"
        f"Жалоб: {reports}"
    )


@dp.message(Command("vip"))
async def admin_give_vip(message: types.Message):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer("Формат: /vip TELEGRAM_ID ДНЕЙ")
        return
    try:
        target, days = int(parts[1]), int(parts[2])
        if days < 1 or days > 365:
            raise ValueError
    except ValueError:
        await message.answer("Проверь Telegram ID и количество дней (1–365).")
        return
    until = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    with db() as con:
        con.execute("UPDATE users SET vip_until=? WHERE tg_id=?", (until, target))
    await message.answer(f"VIP выдан пользователю {target} на {days} дней.")


async def main():
    init_db()
    try:
        me = await bot.get_me()
        logging.info("Telegram connection OK. Bot: @%s (id=%s)", me.username, me.id)
        logging.info("Database: %s", DB_PATH)
        if not ADMIN_ID:
            logging.warning("ADMIN_ID is not set. Admin commands /stats and /vip are disabled.")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    except Exception:
        logging.exception("Fatal bot startup/polling error")
        raise
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.info("Bot stopped by operator")
