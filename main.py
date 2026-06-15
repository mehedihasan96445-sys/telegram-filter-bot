import telebot
from google import genai
from PIL import Image
import io
import re
import os
import time
import threading

# 🔐 আপনার দেওয়া আসল চাবি দুটি
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "8856333113:AAFsq3VROAG66L693CVO3TGYulYaOCR0V4E")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "AQ.Ab8RN6IGVcx6pOsTbMYT3cyRrraGi4j0iK9wDKIhUBYLikWw4w")

bot = telebot.TeleBot(TELEGRAM_TOKEN)
ai_client = genai.Client(api_key=GEMINI_API_KEY)

album_storage = {}
album_lock = threading.Lock()

# 🗺️ এআই-এর জন্য সর্বোচ্চ ফ্লেক্সিবিল বর্ডার প্রম্পট (Adaptive Red-White Boundary Rule)
AI_MASTER_PROMPT = """
You are a highly adaptable industrial inspection AI. Your task is to extract water meter readings based on their physical layout under tricky camera angles.
The image contains exactly 5 meters from left to right.

⚠️ ADAPTIVE BOUNDARY RULE FOR TRICKY CAMERA ANGLES (CRITICAL):
The counter dial has a WHITE background section on the left and a RED background section on the right. Due to varying camera positions, parts of the white or red sections may be hidden or cut off. 

Your extraction logic for each meter must be dynamic:
1. Locate the clear boundary/line where the WHITE background meets the RED background on the roller counter.
2. Under any camera angle or reflection, you MUST ONLY collect the digits that are strictly on the WHITE background to the left of this boundary.
3. Completely IGNORE, OMIT, and DROP any digits on the RED background, even if they are fully visible.
4. If the camera angle hides the far-left white digits (only 1, 2, or 3 white digits are visible before the red section starts), collect ONLY those visible white digits (e.g., "12", "045", etc.).
5. If the camera angle hides the red section but all white digits are fully visible, grab all 4 white digits.
6. Summary: Use the red-white transition line as your wall. Extract whatever numbers are visible on the white side immediately to the left of that wall.

Format the output strictly as a comma-separated list of just the 5 readings from left to right, like this:
0012,024,05,0112,0098
Do not include any meter tags, markdown, or extra explanations. Just the 5 readings.
"""


def get_dynamic_tags(block, level):
    """আপনার দেওয়া চার্ট অনুযায়ী ফিক্সড ৫টি মিটারের ট্যাগ জেনারেট করার লজিক"""
    if block == "b":
        return [f"b-{level}-06", f"b-{level}-08", f"b-{level}-10", f"b-{level}-12", f"b-{level}-11"]
    elif block == "c":
        return [f"b-{level}-01", f"b-{level}-02", f"c-{level}-05", f"c-{level}-03A", f"c-{level}-03"]
    elif block == "a":
        return [f"a-{level}-03", f"a-{level}-05", f"a-{level}-07", f"a-{level}-09", f"a-{level}-10"]
    return []


def process_single_image_data(image, block_letter, level_number):
    """Gemini থেকে রিডিং এনে ফিক্সড ট্যাগের সাথে ম্যাপ করার মেইন লজিক"""
    full_instructions = f"{AI_MASTER_PROMPT}\n\nTarget: Extract exactly 5 readings from left to right using the adaptive boundary rule."

    response = ai_client.models.generate_content(
        model='gemini-2.5-flash',
        contents=[image, full_instructions]
    )

    raw_text = response.text.strip()
    readings = [r.strip() for r in raw_text.split(',') if r.strip()]

    fixed_tags = get_dynamic_tags(block_letter, level_number)

    pairs = []
    for i in range(5):
        tag = fixed_tags[i]
        reading = readings[i] if i < len(readings) else "can't read"
        pairs.append((tag, reading))

    return pairs


def process_album_images(chat_id, media_group_id):
    time.sleep(2.5)
    with album_lock:
        if media_group_id not in album_storage:
            return
        album_data = album_storage[media_group_id]
        del album_storage[media_group_id]

    caption = album_data['caption']
    photos = album_data['photos']

    match = re.match(r'([abc])\s*(\d+)', caption)
    if not match:
        bot.send_message(chat_id, "❌ ভুল ফরম্যাট! ক্যাপশনে 'b 11' এভাবে লিখুন।")
        return

    block_letter = match.group(1)
    level_number = match.group(2)

    status_msg = bot.send_message(chat_id,
                                  f"📸 অ্যালবামে {len(photos)}টি ছবি প্রসেস হচ্ছে (ব্লক: {block_letter.upper()}, LEVL: {level_number})...")

    for index, photo_id in enumerate(photos, start=1):
        try:
            file_info = bot.get_file(photo_id)
            downloaded_file = bot.download_file(file_info.file_path)
            image = Image.open(io.BytesIO(downloaded_file))

            pairs = process_single_image_data(image, block_letter, level_number)

            final_report = f"📋 **মিটার রিডিং রিপোর্ট [ছবি: {index}] (ব্লক: {block_letter.upper()}, লেভেল: {level_number}):**\n"
            final_report += "⚠️ *অ্যাঙ্গেল এডজাস্টেড ডাইনামিক সাদা রিডিং*\n"
            final_report += "━━━━━━━━━━━━━━━━━━━━\n"
            for tag, reading in pairs:
                final_report += f"🔹 **{tag.upper()}** ──> `{reading}`\n"
            final_report += "━━━━━━━━━━━━━━━━━━━━\n"
            final_report += "✅ ছবির পজিশন ও অ্যাঙ্গেল অনুযায়ী ফিক্সড ৫টি মিটার সাজানো হয়েছে।"

            bot.send_message(chat_id, final_report, parse_mode="Markdown")

        except Exception as e:
            bot.send_message(chat_id, f"⚠️ ছবি নম্বর {index} রিড করতে সমস্যা হয়েছে।")

    bot.delete_message(chat_id, status_msg.message_id)


@bot.message_handler(content_types=['photo'])
def handle_photo(message):
    user_text = message.caption.strip().lower() if message.caption else ""

    if message.media_group_id:
        with album_lock:
            if message.media_group_id not in album_storage:
                album_storage[message.media_group_id] = {'photos': [], 'caption': ""}
                threading.Thread(target=process_album_images, args=(message.chat.id, message.media_group_id)).start()
            album_storage[message.media_group_id]['photos'].append(message.photo[-1].file_id)
            if user_text:
                album_storage[message.media_group_id]['caption'] = user_text
        return

    try:
        match = re.match(r'([abc])\s*(\d+)', user_text)
        if not match:
            bot.reply_to(message, "❌ ভুল ফরম্যাট! ক্যাপশনে অবশ্যই যেমন: `b 11` লিখে দিন।")
            return

        block_letter = match.group(1)
        level_number = match.group(2)

        reply_msg = bot.reply_to(message,
                                 f"📸 ছবি পেয়েছি (ব্লক: {block_letter.upper()}, লেভেল: {level_number})...\nএআই রিডিং চেক করছে...")

        file_info = bot.get_file(message.photo[-1].file_id)
        downloaded_file = bot.download_file(file_info.file_path)
        image = Image.open(io.BytesIO(downloaded_file))

        pairs = process_single_image_data(image, block_letter, level_number)

        final_report = f"📋 **মিটার রিডিং রিপোর্ট (ব্লক: {block_letter.upper()}, লেভেল: {level_number}):**\n"
        final_report += "⚠️ *অ্যাঙ্গেল এডজাস্টেড ডাইনামিক সাদা রিডিং*\n"
        final_report += "━━━━━━━━━━━━━━━━━━━━\n"
        for tag, reading in pairs:
            final_report += f"🔹 **{tag.upper()}** ──> `{reading}`\n"
        final_report += "━━━━━━━━━━━━━━━━━━━━\n"
        final_report += "✅ ছবির পজিশন ও অ্যাঙ্গেল অনুযায়ী ফিক্সড ৫টি মিটার সাজানো হয়েছে।"

        bot.edit_message_text(final_report, reply_msg.chat.id, reply_msg.message_id, parse_mode="Markdown")

    except Exception as e:
        bot.send_message(message.chat.id, "⚠️ একটি সমস্যা হয়েছে, দয়া করে আবার চেষ্টা করুন।")


print("🤖 অ্যাঙ্গেল-প্রুফ ডাইনামিক ফিল্টার বট সফলভাবে চালু হয়েছে...")
bot.infinity_polling()