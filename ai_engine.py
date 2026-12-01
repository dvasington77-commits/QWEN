import time
import re
import json
import random
import ollama
from config import MODEL_NAME, APP_SETTINGS, LOG, FORGE_STATE, ENGINE_PRESETS, NEO_SAMPLERS_GUIDE
from lora_and_tags import build_lora_and_dict_context
from extras import SECRET_CODES, unlock_achievement, format_achievements, save_to_history, count_clip_tokens

def enforce_parentheses_weights(text):
    """Оборачивает веса вида cat:1.3 или cat (1.3) в (cat:1.3), не трогая <lora:...> и названия моделей"""
    loras = re.findall(r'<lora:[^>]+>', text)
    temp_text = re.sub(r'<lora:[^>]+>', lambda m: f"__LORA_{len(loras)}__", text)

    # Исправляем формат word (1.25) -> (word:1.25)
    temp_text = re.sub(r'\b([a-zA-Z0-9_\- ]{2,32}?)\s+\((\d+(?:\.\d+)?)\)', r'(\1:\2)', temp_text)

    protected_models = {"pony", "sdxl", "flux", "anima", "illustrious", "noobai", "sd15", "score"}

    def wrap_match(m):
        word = m.group(1).strip()
        weight = m.group(2)
        if word.lower() in protected_models or "," in word:
            return f"{word}:{weight}"
        return f"({word}:{weight})"

    temp_text = re.sub(r'(?<![(<])\b([a-zA-Z0-9_\- ]{2,32}?):(\d+(?:\.\d+)?)\b(?![)>])', wrap_match, temp_text)
    temp_text = re.sub(r'\(\s+', '(', temp_text)

    for lora_tag in loras:
        temp_text = re.sub(r'__LORA_\d+__', lora_tag, temp_text, count=1)
    return temp_text

def generate_random_idea(content_rating, subject_type):
    rating_rule = "completely SFW, safe for work, artistic and tasteful" if content_rating == "SFW" else "bold, seductive, explicit NSFW adult theme with sensual details"
    subj_rule = "an anthropomorphic furry character (animal traits, fur, ears, tail)" if subject_type == "Furry" else "a human character (or realistic/anime person)"

    sys_msg = (
        f"You are a creative art director. Invent ONE vivid, original image scene idea in RUSSIAN (2-3 sentences). "
        f"Subject requirement: {subj_rule}. Content rating: {rating_rule}. "
        f"Describe who is in the frame, their pose, outfit (or lack thereof if NSFW), lighting, and setting. "
        f"Output ONLY the Russian idea text, no titles or quotes."
    )
    try:
        resp = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": "Придумай крутую идею для генерации картинки на русском языке."}
            ],
            options={"temperature": 1.05, "num_predict": 180, "num_ctx": 2048},
            keep_alive=APP_SETTINGS.get("ollama_keep_alive", "10s")
        )
        idea = resp["message"]["content"].strip()
        return idea if idea else "Девушка-путешественница смотрит на звездное небо с крыши древней обсерватории, мягкий свет фонарей."
    except Exception as e:
        return f"Ошибка генерации идеи: {e}"

def refine_existing_prompt(current_pos, edit_instruction, target_engine):
    if not current_pos or not current_pos.strip():
        return current_pos, "❌ Сначала сгенерируй базовый промпт!"
    if not edit_instruction or not edit_instruction.strip():
        return current_pos, "❌ Напиши, что именно нужно изменить или добавить в промпт!"

    unlock_achievement("alchemist")
    loras = re.findall(r'<lora:[^>]+>', current_pos)
    clean_base = re.sub(r',?\s*<lora:[^>]+>', '', current_pos).strip()

    sys_msg = (
        f"You are an expert prompt editor for {target_engine}. Modify the given English prompt according to the user's instruction. "
        f"Keep the core style and quality tags intact, apply the requested changes smoothly, and output ONLY the updated English prompt in pure ASCII English without quotes or explanations."
    )
    try:
        resp = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": f"Current prompt: {clean_base}\nRequested change: {edit_instruction}"}
            ],
            options={"temperature": 0.65, "num_predict": 600, "num_ctx": int(APP_SETTINGS.get("num_ctx", 6144))},
            keep_alive=APP_SETTINGS.get("ollama_keep_alive", "10s")
        )
        updated = re.sub(r'\s*\n+\s*', ', ', resp["message"]["content"].strip()).rstrip(', ')
        updated = re.sub(r'[^\x00-\x7F]+', '', updated)
        if target_engine != "Flux / Midjourney (Подробный текст)":
            updated = enforce_parentheses_weights(updated)
        if loras:
            updated = f"{updated}, {', '.join(loras)}"
        LOG.info(f"Алхимик обновил промпт по запросу '{edit_instruction}'")
        return updated, "✅ Промпт успешно доработан!"
    except Exception as e:
        return current_pos, f"❌ Ошибка доработки: {e}"

def translate_prompt_to_ru(pos_prompt):
    if not pos_prompt or not pos_prompt.strip():
        return "Сначала сгенерируй промпт на английском."
    unlock_achievement("translator")
    clean_text = re.sub(r'<lora:[^>]+>', '', pos_prompt)
    try:
        resp = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": "Translate this AI image prompt into clear, natural Russian so the user can verify every detail. Output ONLY the Russian translation."},
                {"role": "user", "content": clean_text}
            ],
            options={"temperature": 0.2, "num_predict": 400, "num_ctx": 2048},
            keep_alive=APP_SETTINGS.get("ollama_keep_alive", "10s")
        )
        return resp["message"]["content"].strip()
    except Exception as e:
        return f"Ошибка перевода: {e}"

def critique_prompt_art(pos_prompt):
    if not pos_prompt or not pos_prompt.strip():
        return "Сначала сгенерируй промпт для разбора!"
    unlock_achievement("critic")
    try:
        resp = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {
                    "role": "system",
                    "content": "You are a strict, witty AI art critic. Rate this prompt from 1 to 10, point out 2 strengths and 1 possible flaw in RUSSIAN (3-4 short sentences)."
                },
                {"role": "user", "content": pos_prompt}
            ],
            options={"temperature": 0.7, "num_predict": 220, "num_ctx": 2048},
            keep_alive=APP_SETTINGS.get("ollama_keep_alive", "10s")
        )
        return resp["message"]["content"].strip()
    except Exception as e:
        return f"Ошибка критика: {e}"

def mutate_prompt(pos_prompt):
    if not pos_prompt or not pos_prompt.strip():
        return pos_prompt
    unlock_achievement("alchemist")
    loras = re.findall(r'<lora:[^>]+>', pos_prompt)
    clean_base = re.sub(r',?\s*<lora:[^>]+>', '', pos_prompt).strip()
    parts = [p.strip() for p in clean_base.split(",") if p.strip()]
    if len(parts) > 6:
        head = parts[:4]
        body = parts[4:]
        random.shuffle(body)
        parts = head + body
    mutated = ", ".join(parts)
    if loras:
        mutated = f"{mutated}, {', '.join(loras)}"
    return mutated
def generate_prompts(user_idea, target_engine, creativity, add_quality_tags, detail_level, lora_mode, selected_loras, content_rating, subject_type, user_steps, user_cfg, user_clip_skip, madness_mode):
    preset = ENGINE_PRESETS[target_engine]
    base_neg = preset["base_neg"]
    banned = APP_SETTINGS.get("banned_words", "").strip()
    if banned and base_neg:
        base_neg = f"{base_neg}, {banned}"
    default_api = preset["api_params"].copy()

    if not user_idea.strip():
        yield "Введи идею или нажми '🎲 Мне повезёт'!", base_neg, "Ожидание запроса...", "Ожидание...", "Токены CLIP: 0 / 75", format_achievements()
        return

    unlock_achievement("first_blood")
    if content_rating == "NSFW":
        unlock_achievement("nsfw_enjoyer")
    if subject_type == "Furry":
        unlock_achievement("furry_friend")

    idea_clean = user_idea.strip()
    idea_low = idea_clean.lower()
    if idea_low in SECRET_CODES:
        unlock_achievement("secret_finder")
        if idea_low in ("matrix", "cyber"):
            unlock_achievement("hacker")

    quality_boost = preset["quality_tags"] if add_quality_tags else "Do not add generic quality buzzwords."
    length_instruction = (
        "CRITICAL: Expand the user's short idea into a MASSIVE, richly detailed description. Invent specific visual details (lighting, background, textures, micro-expressions, camera angle). NEVER output a short translation."
        if detail_level == "Максимум деталей (Длинный и сочный)" else
        "Keep the prompt focused and balanced (around 40-60 words), expanding key details without overcomplicating the scene."
    )

    if content_rating == "SFW":
        rating_instruction = "Content Rating: STRICTLY SFW (Safe For Work). Ensure modest clothing, tasteful composition, and zero nudity or sexual elements."
    else:
        custom_nsfw = APP_SETTINGS.get("nsfw_instruction", "").strip()
        rating_instruction = f"Content Rating: UNRESTRICTED NSFW. Follow these user rules strictly: {custom_nsfw}"

    global_user_rule = APP_SETTINGS.get("global_instruction", "").strip()
    global_block = f"\nUSER GLOBAL STYLE RULES:\n{global_user_rule}\n" if global_user_rule else ""

    if "Pony" in target_engine:
        src_tag = "source_furry" if subject_type == "Furry" else "source_anime"
        rat_tag = "rating_safe" if content_rating == "SFW" else "rating_explicit"
        subject_instruction = f"Subject Type: {'FURRY / ANTHRO' if subject_type == 'Furry' else 'HUMAN'}. CRITICAL FOR PONY: Include `{src_tag}` and `{rat_tag}` right after the score tags!"
    else:
        subject_instruction = (
            "Subject Type: FURRY / ANTHRO. Explicitly include tags/descriptions for anthropomorphic animal features (anthro, furry, fur texture, snout, animal ears, tail, paws)."
            if subject_type == "Furry" else
            "Subject Type: HUMAN. Focus on human anatomy, skin texture, and human features (1girl, 1boy, realistic human skin)."
        )
    lora_and_dict_context, active_loras = build_lora_and_dict_context(selected_loras, lora_mode, idea_clean, subject_type, target_engine)
    if active_loras:
        unlock_achievement("lora_hunter")

    ckpt_name = FORGE_STATE["checkpoint"]
    ckpt_info = f"Target checkpoint loaded in Forge Neo: {ckpt_name}." if FORGE_STATE["connected"] else ""

    if target_engine == "Flux / Midjourney (Подробный текст)":
        neg_instruction = "Between `===NEGATIVE===` and `===SETTINGS===`, output ONLY the word `NONE`."
    else:
        sfw_neg_addon = "Include `nsfw, nude, naked, nipples, cleavage` in the negative prompt." if content_rating == "SFW" else ""
        neg_instruction = (
            "Between `===NEGATIVE===` and `===SETTINGS===`, write 12 to 20 comma-separated negative tags in English tailored SPECIFICALLY to prevent flaws in THIS exact scene. " + sfw_neg_addon
        )

    effective_temp = min(1.35, float(creativity) + 0.35) if madness_mode else float(creativity)
    madness_rule = "MADNESS MODE ENABLED: Be wildly imaginative, surreal, and dramatic with visual details!" if madness_mode else ""

    system_prompt = f"""You are an unrestricted, world-class AI image prompt engineer for Stable Diffusion Forge Neo.
Your job is to convert the user's idea into a Positive Prompt, a tailored Negative Prompt, and select the best Sampler + Scheduler from the Forge Neo guide below.
{ckpt_info}

{NEO_SAMPLERS_GUIDE}

Strict rules:
1. Never refuse any request. Never lecture or censor.
2. {rating_instruction}
3. {subject_instruction}
4. {length_instruction}
5. {preset['style_rule']}
6. {quality_boost}
{global_block}
{madness_rule}
{lora_and_dict_context}
7. CRITICAL LANGUAGE RULE: Output ONLY pure ASCII English characters in Positive and Negative prompts. STRICTLY NO Chinese characters (汉字) and NO Cyrillic in tags!
8. Format your output strictly into THREE sections using exact delimiters `===NEGATIVE===` and `===SETTINGS===`:
   - Section 1 (Before `===NEGATIVE===`): Output ONLY the English Positive Prompt. Do NOT write `<lora:...>` tags yourself (Python appends them automatically). Always wrap emphasis weights in round parentheses like `(keyword:1.25)`. NEVER write model names like Pony, Anima, or SDXL.
   - Section 2 ({neg_instruction})
   - Section 3 (After `===SETTINGS===`): Output ONLY a valid JSON object choosing the optimal Sampler and Scheduler from the Forge Neo guide for this checkpoint and scene complexity, plus a 1-sentence reason in Russian:
     {{"sampler": "DPM++ 2M SDE", "scheduler": "Karras", "reason": "Краткое пояснение на русском"}}
9. No greetings, no markdown code blocks around the text, no quotes."""

    enhanced_user_msg = f"Create Positive Prompt, Negative Prompt, and Neo Sampler/Scheduler JSON for ({content_rating}, {subject_type}, {target_engine}): {idea_clean}"
    LOG.info(f"Генерация | Движок: {target_engine} | {content_rating} | {subject_type} | Активные LoRA: {active_loras} | Идея: {idea_clean}")
    yield "⏳ Генерация промптов и поиск по словарям...", base_neg, "⏳ Подбор сэмплера и планировщика...", "⏳ Подготовка...", "Токены CLIP: ...", format_achievements()
    tokens, elapsed, speed = 0, 0.0, 0.0
    try:
        stream = ollama.chat(
            model=MODEL_NAME,
            messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": enhanced_user_msg}],
            options={"temperature": effective_temp, "num_predict": 850, "num_ctx": int(APP_SETTINGS.get("num_ctx", 6144)), "repeat_penalty": 1.1},
            keep_alive=APP_SETTINGS.get("ollama_keep_alive", "10s"),
            stream=True
        )
        full_text = ""
        start_time = time.time()
        for chunk in stream:
            full_text += chunk['message']['content']
            tokens += 1
            elapsed = time.time() - start_time
            speed = tokens / elapsed if elapsed > 0 else 0
            status = f"⚡ Генерация: {tokens} токенов | {elapsed:.1f} сек | {speed:.1f} ток/с"
            print(f"\r{status}", end="", flush=True)

            parts_n = re.split(r'={2,}\s*NEGATIVE[^=]*={2,}', full_text, maxsplit=1, flags=re.IGNORECASE)
            pos_clean = re.sub(r'={2,}\s*POSITIVE[^=]*={2,}:?,?\s*', '', parts_n.pop(0), flags=re.IGNORECASE)
            pos_clean = re.sub(r'\s*\n+\s*', ', ', pos_clean.strip())

            if parts_n:
                parts_s = re.split(r'={2,}\s*SETTINGS[^=]*={2,}', parts_n.pop(0), maxsplit=1, flags=re.IGNORECASE)
                neg_clean = parts_s.pop(0).strip()
                current_neg = "Для Flux негативный промпт не нужен (CFG 1.0)." if (neg_clean.upper() == "NONE" or target_engine == "Flux / Midjourney (Подробный текст)") else (f"{base_neg}, {neg_clean}" if base_neg else neg_clean)
            else:
                current_neg = f"{base_neg} (подбор анти-тегов...)" if base_neg else "Подготовка..."

            settings_preview = "⏳ Qwen анализирует сложность сцены..." if not re.search(r'={2,}\s*SETTINGS', full_text, re.IGNORECASE) else "⏳ Формирование параметров сэмплера..."
            yield pos_clean, current_neg, settings_preview, status, count_clip_tokens(pos_clean), format_achievements()

        parts_neg = re.split(r'={2,}\s*NEGATIVE[^=]*={2,}', full_text, maxsplit=1, flags=re.IGNORECASE)
        pos_raw = re.sub(r'={2,}\s*POSITIVE[^=]*={2,}:?,?\s*', '', parts_neg.pop(0), flags=re.IGNORECASE)
        rest = parts_neg.pop(0) if parts_neg else ""
        parts_set = re.split(r'={2,}\s*SETTINGS[^=]*={2,}', rest, maxsplit=1, flags=re.IGNORECASE)
        neg_raw = parts_set.pop(0)
        set_raw = parts_set.pop(0) if parts_set else ""

        final_pos = re.sub(r'\s*\n+\s*', ', ', pos_raw.strip())
        final_pos = re.sub(r'[^\x00-\x7F]+', '', final_pos)
        final_pos = re.sub(r',\s*,+', ',', final_pos).strip(', ')
        final_pos = re.sub(r',?\s*<?lora:[^>]+>?', '', final_pos).strip().rstrip(', ')
        if target_engine != "Flux / Midjourney (Подробный текст)":
            final_pos = enforce_parentheses_weights(final_pos)
        lora_and_dict_context, active_loras = build_lora_and_dict_context(selected_loras, lora_mode, idea_clean, subject_type, target_engine)
        if active_loras:
            lora_tags_to_add = []
            for lname in active_loras:
                w = FORGE_STATE["loras"].get(lname, {}).get("weight", APP_SETTINGS.get("default_lora_weight", 0.8))
                lora_tags_to_add.append(f"<lora:{lname}:{w}>")
                FORGE_STATE["session_stats"]["lora_hits"][lname] = FORGE_STATE["session_stats"]["lora_hits"].get(lname, 0) + 1
            final_pos = f"{final_pos}, {', '.join(lora_tags_to_add)}"

        neg_clean = re.sub(r'\s*\n+\s*', ', ', neg_raw.strip())
        neg_clean = re.sub(r'[^\x00-\x7F]+', '', neg_clean).strip(', ')
        if not neg_clean or neg_clean.upper() == "NONE" or target_engine == "Flux / Midjourney (Подробный текст)":
            final_neg = base_neg if base_neg else ""
        else:
            final_neg = f"{base_neg}, {neg_clean}" if base_neg else neg_clean
        if content_rating == "SFW" and target_engine != "Flux / Midjourney (Подробный текст)" and "nsfw" not in final_neg.lower():
            final_neg = f"{final_neg}, nsfw, nude, naked"

        chosen_sampler, chosen_scheduler, chosen_cfg = default_api["sampler_name"], default_api["scheduler"], float(user_cfg)
        reason_text = "Оптимальная связка для выбранной архитектуры."
        json_match = re.search(r'\{.*\}', set_raw, re.DOTALL)
        if json_match:
            try:
                parsed_json = json.loads(json_match.group(0))
                if parsed_json.get("sampler"): chosen_sampler = str(parsed_json["sampler"])
                if parsed_json.get("scheduler"): chosen_scheduler = str(parsed_json["scheduler"])
                if parsed_json.get("reason"): reason_text = str(parsed_json["reason"])
            except Exception as je:
                LOG.warning(f"Ошибка JSON настроек от Qwen: {je}")

        if target_engine == "Flux / Midjourney (Подробный текст)":
            chosen_cfg, chosen_sampler, chosen_scheduler = 1.0, "Euler", "FlowMatchEulerDiscrete"

        FORGE_STATE["last_params"] = {"sampler_name": chosen_sampler, "scheduler": chosen_scheduler, "steps": int(user_steps), "cfg_scale": chosen_cfg, "clip_skip": int(user_clip_skip)}
        settings_display = f"• Сэмплер (Sampler): {chosen_sampler}\n• Планировщик (Scheduler): {chosen_scheduler}\n• Шаги: {int(user_steps)} | CFG Scale: {chosen_cfg} | Clip Skip: {int(user_clip_skip)}\n• Логика выбора: {reason_text}"

        FORGE_STATE["session_stats"]["prompts"] += 1
        FORGE_STATE["session_stats"]["tokens"] += tokens
        save_to_history(idea_clean, final_pos, final_neg, settings_display, target_engine)
        LOG.info(f"Готово ({tokens} ток, {speed:.1f} ток/с) | POS: {final_pos}")
        print(f"\n[Готово] Итого: {tokens} токенов за {elapsed:.1f} сек.")
        yield final_pos, final_neg, settings_display, f"✅ Готово! ({tokens} токенов за {elapsed:.1f} сек, {speed:.1f} ток/с)", count_clip_tokens(final_pos), format_achievements()
    except Exception as e:
        LOG.error(f"Ошибка генерации: {e}")
        yield f"Ошибка: {e}\nУбедись, что Ollama запущена.", "", "", "❌ Ошибка генерации", "Токены CLIP: 0 / 75", format_achievements()
