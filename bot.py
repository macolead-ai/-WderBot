import logging
import os
import io
import asyncio
from aiohttp import web
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    CallbackQueryHandler,
    MessageHandler,
    filters,
)
from PIL import Image, ImageDraw, ImageFont

# Enable logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ.get('BOT_TOKEN')

# Limits
MAX_FILE_SIZE = 15 * 1024 * 1024  # 15 MB

# Modes
MODE_TEXT_WAIT_IMAGE   = "text_wait_image"
MODE_TEXT_WAIT_TEXT    = "text_wait_text"
MODE_TEXT_WAIT_POS     = "text_wait_pos"
MODE_LOGO_WAIT_IMAGE   = "logo_wait_image"
MODE_LOGO_WAIT_LOGO    = "logo_wait_logo"
MODE_LOGO_WAIT_POS     = "logo_wait_pos"

# Positions
POSITIONS = [
    ("↖️ Top-Left",     "tl"),
    ("⬆️ Top-Center",   "tc"),
    ("↗️ Top-Right",    "tr"),
    ("⬅️ Mid-Left",     "ml"),
    ("⏺ Center",       "mc"),
    ("➡️ Mid-Right",    "mr"),
    ("↙️ Bottom-Left",  "bl"),
    ("⬇️ Bottom-Center","bc"),
    ("↘️ Bottom-Right", "br"),
    ("🟦 Tiled",        "tile"),
]

# Text colors
TEXT_COLORS = [
    ("⚪ White",  (255, 255, 255)),
    ("⚫ Black",  (0, 0, 0)),
    ("🔴 Red",    (231, 76, 60)),
    ("🔵 Blue",   (52, 152, 219)),
    ("🟡 Yellow", (241, 196, 15)),
]


# ---------- Helpers ----------

def main_menu_markup() -> InlineKeyboardMarkup:
    keyboard = [
        [InlineKeyboardButton("✏️ Text Watermark", callback_data="menu_text")],
        [InlineKeyboardButton("🖼 Logo Watermark", callback_data="menu_logo")],
        [InlineKeyboardButton("ℹ️ Help", callback_data="menu_help")],
    ]
    return InlineKeyboardMarkup(keyboard)


def position_markup() -> InlineKeyboardMarkup:
    rows = []
    for i in range(0, len(POSITIONS), 3):
        row = [InlineKeyboardButton(lbl, callback_data=f"pos_{key}")
               for lbl, key in POSITIONS[i:i+3]]
        rows.append(row)
    rows.append([InlineKeyboardButton("🏠 Main Menu", callback_data="menu_home")])
    return InlineKeyboardMarkup(rows)


def color_markup() -> InlineKeyboardMarkup:
    rows = []
    for i in range(0, len(TEXT_COLORS), 2):
        row = []
        for lbl, _ in TEXT_COLORS[i:i+2]:
            row.append(InlineKeyboardButton(lbl, callback_data=f"col_{lbl.split()[1]}"))
        rows.append(row)
    rows.append([InlineKeyboardButton("🏠 Main Menu", callback_data="menu_home")])
    return InlineKeyboardMarkup(rows)


def reset_user_state(context: ContextTypes.DEFAULT_TYPE) -> None:
    for key in ('mode', 'base_image', 'logo_image', 'wm_text', 'wm_color', 'wm_kind'):
        context.user_data.pop(key, None)


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def get_color_rgb(name: str):
    for lbl, rgb in TEXT_COLORS:
        if lbl.split()[1] == name:
            return rgb
    return (255, 255, 255)


# ---------- Commands ----------

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    logger.info(f"User {user.id} started the bot")
    reset_user_state(context)

    welcome = (
        "👋 *Welcome to Watermark Bot!*\n\n"
        "I add watermarks to your images to protect your work.\n\n"
        "✨ *Two options:*\n"
        "• ✏️ Text watermark (any custom text)\n"
        "• 🖼 Logo watermark (your own image)\n\n"
        "📍 10 position options (corners, center, tiled)\n\n"
        f"_Max file size: 15 MB._\n\n"
        "Tap below to begin:"
    )
    await update.message.reply_text(welcome, reply_markup=main_menu_markup(), parse_mode='Markdown')


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "ℹ️ *How to use*\n\n"
        "*✏️ Text Watermark:*\n"
        "1. Tap Text Watermark\n"
        "2. Send the base image\n"
        "3. Type the watermark text\n"
        "4. Pick a color & position\n\n"
        "*🖼 Logo Watermark:*\n"
        "1. Tap Logo Watermark\n"
        "2. Send the base image\n"
        "3. Send the logo image (PNG with transparency works best)\n"
        "4. Pick a position\n\n"
        "Use /cancel anytime to reset."
    )
    if update.message:
        await update.message.reply_text(text, parse_mode='Markdown', reply_markup=main_menu_markup())
    else:
        await update.callback_query.edit_message_text(
            text, parse_mode='Markdown', reply_markup=main_menu_markup()
        )


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    reset_user_state(context)
    await update.message.reply_text(
        "❌ Cancelled. Use /start to begin again.",
        reply_markup=main_menu_markup(),
    )


# ---------- Menu callbacks ----------

async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "menu_home":
        reset_user_state(context)
        await query.edit_message_text(
            "🏠 *Main Menu*\nChoose an option below:",
            reply_markup=main_menu_markup(),
            parse_mode='Markdown',
        )

    elif data == "menu_help":
        await help_command(update, context)

    elif data == "menu_text":
        context.user_data['mode'] = MODE_TEXT_WAIT_IMAGE
        context.user_data['wm_kind'] = 'text'
        await query.edit_message_text(
            "✏️ *Text Watermark*\n\nStep 1/3: Send me the *base image* to watermark.",
            parse_mode='Markdown',
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("🏠 Main Menu", callback_data="menu_home")]]
            ),
        )

    elif data == "menu_logo":
        context.user_data['mode'] = MODE_LOGO_WAIT_IMAGE
        context.user_data['wm_kind'] = 'logo'
        await query.edit_message_text(
            "🖼 *Logo Watermark*\n\nStep 1/3: Send me the *base image* to watermark.",
            parse_mode='Markdown',
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("🏠 Main Menu", callback_data="menu_home")]]
            ),
        )

    elif data.startswith("col_"):
        color_name = data.split("_", 1)[1]
        context.user_data['wm_color'] = color_name
        context.user_data['mode'] = MODE_TEXT_WAIT_POS
        await query.edit_message_text(
            f"🎨 Color: *{color_name}*\n\nStep 3/3: Choose watermark *position*:",
            reply_markup=position_markup(),
            parse_mode='Markdown',
        )

    elif data.startswith("pos_"):
        pos = data.split("_", 1)[1]
        await do_apply(update, context, pos)


# ---------- File handlers ----------

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await handle_incoming(update, context, update.message.document)


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.photo:
        return
    largest = update.message.photo[-1]
    fake_doc = type("Obj", (), {
        "file_id": largest.file_id,
        "file_name": f"photo_{largest.file_unique_id}.jpg",
        "file_size": largest.file_size,
        "mime_type": "image/jpeg",
    })()
    await handle_incoming(update, context, fake_doc)


async def handle_incoming(update, context, doc):
    mode = context.user_data.get('mode')
    if not doc:
        return

    if mode not in (MODE_TEXT_WAIT_IMAGE, MODE_LOGO_WAIT_IMAGE, MODE_LOGO_WAIT_LOGO):
        await update.message.reply_text(
            "Please pick an action first.", reply_markup=main_menu_markup()
        )
        return

    fname = (doc.file_name or "image.jpg").lower()
    allowed = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
    if not fname.endswith(allowed):
        await update.message.reply_text("⚠️ Send a JPG, PNG, WEBP, or BMP image.")
        return

    if doc.file_size and doc.file_size > MAX_FILE_SIZE:
        await update.message.reply_text(
            f"⚠️ File too large ({human_size(doc.file_size)}). Max is 15 MB."
        )
        return

    file_info = {
        "file_id": doc.file_id,
        "name": doc.file_name or "image.jpg",
        "size": doc.file_size or 0,
    }

    if mode == MODE_TEXT_WAIT_IMAGE:
        context.user_data['base_image'] = file_info
        context.user_data['mode'] = MODE_TEXT_WAIT_TEXT
        await update.message.reply_text(
            f"✅ Got base image.\n\nStep 2/3: Send me the *watermark text* (max 60 chars).",
            parse_mode='Markdown',
        )

    elif mode == MODE_LOGO_WAIT_IMAGE:
        context.user_data['base_image'] = file_info
        context.user_data['mode'] = MODE_LOGO_WAIT_LOGO
        await update.message.reply_text(
            f"✅ Got base image.\n\nStep 2/3: Send me the *logo image* "
            "(PNG with transparency works best).",
            parse_mode='Markdown',
        )

    elif mode == MODE_LOGO_WAIT_LOGO:
        context.user_data['logo_image'] = file_info
        context.user_data['mode'] = MODE_LOGO_WAIT_POS
        await update.message.reply_text(
            "✅ Got logo.\n\nStep 3/3: Choose watermark *position*:",
            reply_markup=position_markup(),
            parse_mode='Markdown',
        )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles watermark text input."""
    if context.user_data.get('mode') != MODE_TEXT_WAIT_TEXT:
        return

    text = (update.message.text or "").strip()
    if not text:
        await update.message.reply_text("⚠️ Empty text. Send the watermark text or /cancel.")
        return
    if len(text) > 60:
        await update.message.reply_text("⚠️ Too long (max 60 chars). Try again or /cancel.")
        return

    context.user_data['wm_text'] = text
    await update.message.reply_text(
        f"✏️ Watermark: *{text}*\n\nNow choose a *color*:",
        reply_markup=color_markup(),
        parse_mode='Markdown',
    )


# ---------- Watermark application ----------

def calc_position(base_size, wm_size, pos):
    """Return (x, y) for given position code."""
    W, H = base_size
    w, h = wm_size
    margin = max(10, int(min(W, H) * 0.025))
    coords = {
        "tl": (margin, margin),
        "tc": ((W - w) // 2, margin),
        "tr": (W - w - margin, margin),
        "ml": (margin, (H - h) // 2),
        "mc": ((W - w) // 2, (H - h) // 2),
        "mr": (W - w - margin, (H - h) // 2),
        "bl": (margin, H - h - margin),
        "bc": ((W - w) // 2, H - h - margin),
        "br": (W - w - margin, H - h - margin),
    }
    return coords.get(pos, coords["br"])


def get_font(size: int):
    """Try to load a TTF font; fallback to default."""
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/Library/Fonts/Arial.ttf",
        "C:\\Windows\\Fonts\\arialbd.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def apply_text_watermark(base_bytes: bytes, text: str, color, pos: str) -> bytes:
    base = Image.open(io.BytesIO(base_bytes)).convert("RGBA")
    W, H = base.size

    # Font size proportional to image
    font_size = max(20, int(min(W, H) * 0.05))
    font = get_font(font_size)

    # Make overlay
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Measure text
    try:
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    except Exception:
        tw, th = draw.textsize(text, font=font)

    rgba = (*color, 200)  # ~80% opacity
    shadow = (0, 0, 0, 160)

    if pos == "tile":
        step_x = tw + 80
        step_y = th + 80
        for y in range(0, H, step_y):
            for x in range(0, W, step_x):
                draw.text((x + 2, y + 2), text, font=font, fill=shadow)
                draw.text((x, y), text, font=font, fill=rgba)
    else:
        x, y = calc_position((W, H), (tw, th), pos)
        draw.text((x + 2, y + 2), text, font=font, fill=shadow)
        draw.text((x, y), text, font=font, fill=rgba)

    combined = Image.alpha_composite(base, overlay).convert("RGB")
    out = io.BytesIO()
    combined.save(out, format="JPEG", quality=92, optimize=True)
    return out.getvalue()


def apply_logo_watermark(base_bytes: bytes, logo_bytes: bytes, pos: str) -> bytes:
    base = Image.open(io.BytesIO(base_bytes)).convert("RGBA")
    logo = Image.open(io.BytesIO(logo_bytes)).convert("RGBA")
    W, H = base.size

    # Scale logo to ~20% of base width
    target_w = max(50, int(W * 0.2))
    ratio = target_w / logo.width
    target_h = max(50, int(logo.height * ratio))
    logo = logo.resize((target_w, target_h), Image.LANCZOS)

    # Apply ~70% opacity
    if logo.mode == "RGBA":
        alpha = logo.split()[3]
        alpha = alpha.point(lambda p: int(p * 0.7))
        logo.putalpha(alpha)

    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))

    if pos == "tile":
        step_x = target_w + 40
        step_y = target_h + 40
        for y in range(0, H, step_y):
            for x in range(0, W, step_x):
                overlay.paste(logo, (x, y), logo)
    else:
        x, y = calc_position((W, H), (target_w, target_h), pos)
        overlay.paste(logo, (x, y), logo)

    combined = Image.alpha_composite(base, overlay).convert("RGB")
    out = io.BytesIO()
    combined.save(out, format="JPEG", quality=92, optimize=True)
    return out.getvalue()


async def do_apply(update: Update, context: ContextTypes.DEFAULT_TYPE, pos: str):
    query = update.callback_query
    kind = context.user_data.get('wm_kind')
    base = context.user_data.get('base_image')

    if not base or not kind:
        await query.edit_message_text(
            "⚠️ Missing data. Start again.", reply_markup=main_menu_markup()
        )
        return

    chat_id = query.message.chat_id
    await query.edit_message_text("⏳ Applying watermark…")

    try:
        # Download base
        tg_file = await context.bot.get_file(base["file_id"])
        in_buf = io.BytesIO()
        await tg_file.download_to_memory(out=in_buf)
        base_bytes = in_buf.getvalue()

        loop = asyncio.get_event_loop()

        if kind == 'text':
            text = context.user_data.get('wm_text', 'WATERMARK')
            color_name = context.user_data.get('wm_color', 'White')
            color = get_color_rgb(color_name)
            out_bytes = await loop.run_in_executor(
                None, apply_text_watermark, base_bytes, text, color, pos
            )
        else:
            logo = context.user_data.get('logo_image')
            if not logo:
                raise RuntimeError("No logo image found.")
            logo_file = await context.bot.get_file(logo["file_id"])
            logo_buf = io.BytesIO()
            await logo_file.download_to_memory(out=logo_buf)
            logo_bytes = logo_buf.getvalue()
            out_bytes = await loop.run_in_executor(
                None, apply_logo_watermark, base_bytes, logo_bytes, pos
            )

        base_name = os.path.splitext(base["name"])[0]
        out_name = f"{base_name}_watermarked.jpg"

        await context.bot.send_document(
            chat_id=chat_id,
            document=InputFile(io.BytesIO(out_bytes), filename=out_name),
            caption=f"✅ *Watermark applied!* ({human_size(len(out_bytes))})",
            parse_mode='Markdown',
            reply_markup=main_menu_markup(),
        )

    except Exception as e:
        logger.error(f"Watermark failed: {e}")
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"❌ Failed: {e}",
            reply_markup=main_menu_markup(),
        )
    finally:
        reset_user_state(context)


# ---------- Dummy web server (keeps Render Web Service alive) ----------

async def health(request):
    return web.Response(text="Bot is running")


async def run_web():
    port = int(os.environ.get("PORT", 10000))
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info(f"Health server listening on port {port}")


# ---------- Runner ----------

async def run_bot():
    if not BOT_TOKEN:
        logger.critical("FATAL: BOT_TOKEN is missing!")
        return

    try:
        application = Application.builder().token(BOT_TOKEN).build()

        application.add_handler(CommandHandler("start", start_command))
        application.add_handler(CommandHandler("help", help_command))
        application.add_handler(CommandHandler("cancel", cancel_command))
        application.add_handler(CallbackQueryHandler(menu_callback))
        application.add_handler(MessageHandler(filters.Document.ALL, handle_document))
        application.add_handler(MessageHandler(filters.PHOTO, handle_photo))
        application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

        await run_web()

        logger.info("Bot is now polling...")
        await application.initialize()
        await application.start()
        await application.updater.start_polling(drop_pending_updates=True)

        stop_event = asyncio.Event()
        await stop_event.wait()

    except Exception as e:
        logger.error(f"Failed to start bot: {e}")
    finally:
        if 'application' in locals():
            await application.stop()
            await application.shutdown()


def main():
    try:
        asyncio.run(run_bot())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user.")
    except Exception as e:
        logger.error(f"Main loop error: {e}")


if __name__ == '__main__':
    main()
