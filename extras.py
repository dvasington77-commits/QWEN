import os
import re
import json
from datetime import datetime
import gradio as gr
from config import LOG, FORGE_STATE, HISTORY_FILE, FAVORITES_FILE, STYLE_BOOSTERS
from lora_and_tags import TAG_DICTS

SECRET_CODES = {
    "iddqd": "GOD_MODE",
    "matrix": "MATRIX_RAIN",
    "party": "CONFETTI",
    "overdrive": "OVERDRIVE_BOOST",
    "uwu": "KAWAII_INVASION",
    "42": "MEANING_OF_LIFE",
    "cyber": "CYBER_GLITCH",
    "konami": "KONAMI_UNLOCK"
}

ACHIEVEMENTS_LIST = [
    ("first_blood", "🩸 Первый промпт"),
    ("lora_hunter", "🎯 Снайпер LoRA"),
    ("batch_lord", "🏭 Конвейер (Батч 4+)"),
    ("nsfw_enjoyer", "🌶️ Ночной режим"),
    ("furry_friend", "🐾 Пушистый след"),
    ("secret_finder", "🕵️ Охотник за пасхалками"),
    ("hacker", "💻 Взломщик матрицы"),
    ("alchemist", "⚗️ Алхимик промптов"),
    ("critic", "🧐 Критик искусства"),
    ("time_traveler", "⏳ Путешественник во времени"),
    ("translator", "🌐 Полиглот"),
    ("collector", "⭐ Коллекционер шедевров")
]

UNLOCKED_ACHIEVEMENTS = set()

def unlock_achievement(code_id):
    if code_id not in UNLOCKED_ACHIEVEMENTS:
        UNLOCKED_ACHIEVEMENTS.add(code_id)
        LOG.info(f"Разблокировано достижение: {code_id}")

def format_achievements():
    lines = []
    for cid, title in ACHIEVEMENTS_LIST:
        mark = "✅" if cid in UNLOCKED_ACHIEVEMENTS else "🔒"
        lines.append(f"{mark} {title}")
    return f"Открыто: {len(UNLOCKED_ACHIEVEMENTS)} из {len(ACHIEVEMENTS_LIST)}\n" + "\n".join(lines)

def save_to_history(idea, pos, neg, settings_str, engine):
    entry = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "engine": engine,
        "idea": idea,
        "positive": pos,
        "negative": neg,
        "settings": settings_str
    }
    history = []
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                history = json.load(f)
        except Exception:
            history = []
    history.insert(0, entry)
    history = history[:100]
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def get_history_display(search_query=""):
    if not os.path.exists(HISTORY_FILE):
        return "История пока пуста."
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            history = json.load(f)
    except Exception:
        return "Ошибка чтения истории."

    q = search_query.strip().lower()
    blocks = []
    for item in history:
        if q and q not in item.get("idea", "").lower() and q not in item.get("positive", "").lower():
            continue
        blocks.append(
            f"[{item['time']}] ({item['engine']})\n"
            f"💡 Идея: {item['idea']}\n"
            f"✨ POS: {item['positive']}\n"
            f"🚫 NEG: {item['negative']}\n"
            f"{'-'*60}"
        )
        if len(blocks) >= 20:
            break
    return "\n".join(blocks) if blocks else "Ничего не найдено по запросу."

def add_to_favorites(pos_prompt, neg_prompt):
    if not pos_prompt or not pos_prompt.strip():
        return "❌ Нечего сохранять в избранное!"
    unlock_achievement("collector")
    try:
        with open(FAVORITES_FILE, "a", encoding="utf-8") as f:
            f.write(f"=== {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ===\nPOS: {pos_prompt}\nNEG: {neg_prompt}\n\n")
        return "⭐ Промпт сохранён в favorites.txt!"
    except Exception as e:
        return f"❌ Ошибка: {e}"

def count_clip_tokens(pos_prompt):
    if not pos_prompt:
        return "Токены CLIP: 0 / 75"
    clean = re.sub(r'<lora:[^>]+>', '', pos_prompt)
    approx_tokens = len(re.findall(r'\w+|[^\w\s]', clean))
    chunks = (approx_tokens // 75) + 1
    warn = " ⚠️ Перегруз (>150)" if approx_tokens > 150 else " ✅ Оптимально"
    return f"📊 CLIP-токены: ~{approx_tokens} (чанков: {chunks} × 75){warn}"

def get_session_stats_report():
    st = FORGE_STATE["session_stats"]
    top_loras = sorted(st["lora_hits"].items(), key=lambda kv: list(kv).pop(1), reverse=True)
    lora_lines = [f"  • {k}: {v} раз(а)" for k, v in top_loras[:10]] if top_loras else ["  • Пока не применялись"]
    return (
        f"📈 Статистика текущей сессии:\n"
        f"• Сгенерировано промптов: {st['prompts']}\n"
        f"• Сгенерировано картинок: {st['images']}\n"
        f"• Обработано токенов Qwen: {st['tokens']}\n"
        f"• Загружено тегов в словарях: Danbooru={len(TAG_DICTS['danbooru'])}, e621={len(TAG_DICTS['e621'])}\n"
        f"• Топ сработавших LoRA:\n" + "\n".join(lora_lines)
    )

def apply_style_booster(current_idea, booster_name):
    tag_str = STYLE_BOOSTERS.get(booster_name, "")
    if not tag_str:
        return current_idea
    if not current_idea.strip():
        return f"Атмосферная сцена ({booster_name})"
    return f"{current_idea.strip()}, {tag_str}"

def check_secret_command(idea_text):
    code = idea_text.strip().lower()
    if code in SECRET_CODES:
        unlock_achievement("secret_finder")
        tag = SECRET_CODES[code]
        if tag == "GOD_MODE":
            return "⚡ АКТИВИРОВАН РЕЖИМ БОГА: Все лимиты сняты, максимальная детализация активирована!", format_achievements()
        elif tag == "MEANING_OF_LIFE":
            return "🌌 Ответ на главный вопрос жизни, вселенной и всего такого — 42. Удачи в генерациях!", format_achievements()
        elif tag == "KAWAII_INVASION":
            return "🌸 UwU режим включён! Добавь немного милоты в свой следующий запрос (✿◠‿◠)", format_achievements()
        elif tag == "OVERDRIVE_BOOST":
            return "🔥 OVERDRIVE! Qwen переведена в режим турбо-вдохновения!", format_achievements()
        elif tag == "KONAMI_UNLOCK":
            unlock_achievement("time_traveler")
            return "🕹️ Чит-код принят! +30 жизней и секретная ачивка разблокирована!", format_achievements()
        else:
            return f"🕵️ Секретный протокол [{tag}] активирован!", format_achievements()
    return gr.update(), format_achievements()
