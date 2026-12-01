import os
import json
import gradio as gr
from config import APP_SETTINGS, SETTINGS_FILE, LOG, FORGE_STATE, ASPECT_RATIOS, STYLE_BOOSTERS, ENGINE_PRESETS
from lora_and_tags import TAG_DICTS, reload_dictionaries
from forge_api import sync_with_forge, send_to_forge
from ai_engine import generate_prompts, generate_random_idea, refine_existing_prompt, translate_prompt_to_ru, critique_prompt_art, mutate_prompt
from extras import format_achievements, get_history_display, add_to_favorites, count_clip_tokens, get_session_stats_report, apply_style_booster, check_secret_command

def on_gallery_select(evt: gr.SelectData, current_selected):
    g_names = FORGE_STATE.get("gallery_names", [])
    if evt.index is None or evt.index >= len(g_names):
        return current_selected
    chosen_name = g_names[evt.index]
    updated = list(current_selected or [])
    if chosen_name in updated:
        updated.remove(chosen_name)
    else:
        updated.append(chosen_name)
    return updated

def inspect_selected_loras(selected_loras):
    if not selected_loras:
        return "LoRA не выбраны. Кликни по карточке в галерее или выбери из списка выше."
    lines = []
    for name in selected_loras:
        info = FORGE_STATE["loras"].get(name)
        if info:
            trigs = ", ".join(info["triggers"]) if info["triggers"] else "нет"
            lines.append(f"• {name} (вес {info['weight']}, база {info['base_model']})\n  Описание: {info['description']}\n  Триггеры: {trigs}")
    return "\n".join(lines)

def save_settings_ui(forge_url, tags_dir, num_ctx, default_w, unload_sec, auto_meta, nsfw_instruction, global_instruction, banned_words):
    APP_SETTINGS["forge_url"] = forge_url.strip() or "http://127.0.0.1:7860"
    APP_SETTINGS["tags_dir"] = tags_dir.strip()
    APP_SETTINGS["num_ctx"] = int(num_ctx)
    APP_SETTINGS["default_lora_weight"] = float(default_w)
    APP_SETTINGS["forge_unload_sec"] = int(unload_sec)
    APP_SETTINGS["auto_save_metadata"] = bool(auto_meta)
    APP_SETTINGS["nsfw_instruction"] = nsfw_instruction.strip()
    APP_SETTINGS["global_instruction"] = global_instruction.strip()
    APP_SETTINGS["banned_words"] = banned_words.strip()
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(APP_SETTINGS, f, ensure_ascii=False, indent=2)
        reload_dictionaries()
        LOG.info("Настройки сохранены в settings.json")
        return f"✅ Настройки сохранены! Загружено тегов: Danbooru={len(TAG_DICTS['danbooru'])}, e621={len(TAG_DICTS['e621'])}"
    except Exception as e:
        LOG.error(f"Ошибка сохранения настроек: {e}")
        return f"❌ Ошибка сохранения: {e}"

TYPEWRITER_JS = """
() => {
    const phrases = [
        "Девушка-киберпанк под неоновым дождем, отражения в лужах...",
        "Древний дракон спит на горе золота в заброшенном храме...",
        "Уютная кофейня в Токио ночью, теплый свет, аниме стиль...",
        "Рыцарь в потрепанных доспехах стоит на краю обрыва на закате...",
        "Заменить куртку на черный кожаный плащ (режим Инпейнт)...",
        "Попробуй ввести секретный код iddqd или matrix в это поле..."
    ];
    let pIdx = 0, cIdx = 0, isDeleting = false, cursorVisible = true;
    if (window._twCursorTimer) clearInterval(window._twCursorTimer);
    window._twCursorTimer = setInterval(() => { cursorVisible = !cursorVisible; }, 450);

    function tick() {
        const textarea = document.querySelector('#idea_box textarea');
        if (!textarea) { setTimeout(tick, 300); return; }
        if (document.activeElement === textarea || textarea.value.length > 0) { setTimeout(tick, 500); return; }
        const current = phrases[pIdx];
        textarea.setAttribute('placeholder', current.substring(0, cIdx) + (cursorVisible ? "|" : " "));
        let delay = isDeleting ? 35 : 75;
        if (!isDeleting && cIdx < current.length) cIdx++;
        else if (!isDeleting && cIdx === current.length) { isDeleting = true; delay = 2000; }
        else if (isDeleting && cIdx > 0) cIdx--;
        else { isDeleting = false; pIdx = (pIdx + 1) % phrases.length; delay = 400; }
        setTimeout(tick, delay);
    }
    tick();
}
"""

CUSTOM_CSS = """
.cyber-glow button.primary { box-shadow: 0 0 12px rgba(255, 110, 64, 0.35); transition: all 0.2s ease; }
.cyber-glow button.primary:hover { transform: translateY(-1px); box-shadow: 0 0 18px rgba(255, 110, 64, 0.65); }
"""
with gr.Blocks(elem_classes=["cyber-glow"]) as app:
    gr.Markdown("## ⚡ Локальная AI Промпт-Студия v6.0 + Forge Neo API")

    with gr.Tabs():
        with gr.Tab("🎨 Генератор"):
            with gr.Group():
                with gr.Row():
                    sync_btn = gr.Button("🔄 Подключиться к Forge Neo и загрузить совместимые LoRA + Словарь", variant="secondary")
                forge_status = gr.Textbox(
                    label="Статус Forge Neo",
                    value=f"Не подключено. Словарей в памяти: Danbooru={len(TAG_DICTS['danbooru'])}, e621={len(TAG_DICTS['e621'])}",
                    lines=3,
                    interactive=False
                )

            with gr.Row():
                with gr.Column(scale=1):
                    with gr.Row():
                        rating_radio = gr.Radio(choices=["SFW", "NSFW"], value="SFW", label="Цензура")
                        subject_radio = gr.Radio(choices=["Human", "Furry"], value="Human", label="Персонажи")
                        madness_chk = gr.Checkbox(value=False, label="🌀 Режим безумия")

                    with gr.Row():
                        idea_input = gr.Textbox(elem_id="idea_box", label="Твоя идея (на русском или английском)", placeholder="", lines=3, scale=4)
                        with gr.Column(scale=1):
                            lucky_btn = gr.Button("🎲 Мне повезёт", variant="secondary")
                            secret_btn = gr.Button("🔑 Код", variant="secondary")

                    with gr.Row():
                        booster_dropdown = gr.Dropdown(choices=list(STYLE_BOOSTERS.keys()), value="🎬 Кино и свет", label="Быстрый усилитель стиля", scale=3)
                        booster_btn = gr.Button("➕ Вкинуть стиль", variant="secondary", scale=1)

                    lora_mode_radio = gr.Radio(
                        choices=[
                            "Автоподбор подходящих LoRA (поиск по каждому слову в тегах)",
                            "Использовать только выбранные вручную",
                            "Не использовать LoRA"
                        ],
                        value="Автоподбор подходящих LoRA (поиск по каждому слову в тегах)",
                        label="Режим работы с LoRA"
                    )
                    lora_dropdown = gr.Dropdown(choices=[], multiselect=True, label="Выбранные LoRA (кликай по иконкам ниже или выбирай тут)", interactive=True)
                    lora_gallery = gr.Gallery(label="Иконки совместимых LoRA (кликни по карточке, чтобы выбрать/снять)", columns=4, height=220, object_fit="cover", allow_preview=False)
                    with gr.Accordion("🔍 Инспектор выбранных LoRA (теги, вес, описание)", open=False):
                        lora_inspector_box = gr.Textbox(label="Детали выбранных LoRA", value="LoRA не выбраны.", lines=4, interactive=False)

                    engine_select = gr.Radio(choices=list(ENGINE_PRESETS.keys()), value="Pony Diffusion (Booru + Score теги)", label="Целевая архитектура")
                    detail_radio = gr.Radio(choices=["Максимум деталей (Длинный и сочный)", "Средний объём (Сбалансированный)"], value="Максимум деталей (Длинный и сочный)", label="Детализация промпта")
                    with gr.Row():
                        creativity_slider = gr.Slider(minimum=0.1, maximum=1.2, value=0.8, step=0.05, label="Фантазия (Temperature)")
                        quality_checkbox = gr.Checkbox(value=True, label="Бустеры качества")
                    submit_btn = gr.Button("✨ Сгенерировать промпт и подобрать настройки Neo", variant="primary")
                    status_box = gr.Textbox(label="Прогресс и скорость", value="Готов к работе", interactive=False)
                with gr.Column(scale=1):
                    pos_output = gr.Textbox(label="Positive Prompt (Готовый промпт со скобками весов и <lora:...>)", lines=7, buttons=["copy"])
                    with gr.Row():
                        clip_tokens_box = gr.Textbox(value="Токены CLIP: 0 / 75", show_label=False, interactive=False, scale=3)
                        fav_btn = gr.Button("⭐ В избранное", variant="secondary", scale=1)
                        mutate_btn = gr.Button("🔀 Перемешать", variant="secondary", scale=1)

                    with gr.Accordion("⚗️ Алхимик и Переводчик промпта", open=False):
                        with gr.Row():
                            edit_input = gr.Textbox(label="Что изменить/добавить", placeholder="Напиши правку...", scale=3)
                            refine_btn = gr.Button("✨ Докрутить", variant="secondary", scale=1)
                        with gr.Row():
                            translate_btn = gr.Button("🌐 Перевести промпт на русский", variant="secondary")
                            critic_btn = gr.Button("🧐 Оценка AI-критика", variant="secondary")
                        helper_output = gr.Textbox(label="Перевод / Рецензия критика / Статус", lines=3, interactive=False)

                    neg_output = gr.Textbox(label="Negative Prompt (Уникальный под твой запрос)", lines=3, buttons=["copy"])
                    settings_output = gr.Textbox(label="⚙️ Автоподбор Сэмплера и Планировщика Forge Neo", value="Настройки появятся после генерации промпта.", lines=4, interactive=False)
                    with gr.Row():
                        aspect_radio = gr.Radio(choices=list(ASPECT_RATIOS.keys()), value="Портрет 2:3 (832x1216)", label="Формат кадра")
                    with gr.Row():
                        steps_slider = gr.Slider(minimum=4, maximum=50, value=28, step=1, label="Шаги (Steps)")
                        cfg_slider = gr.Slider(minimum=1.0, maximum=15.0, value=6.0, step=0.5, label="CFG Scale")
                        clip_slider = gr.Slider(minimum=1, maximum=2, value=2, step=1, label="Clip Skip")
                    with gr.Row():
                        batch_slider = gr.Slider(minimum=1, maximum=8, value=1, step=1, label="Batch Count")
                        seed_input = gr.Number(value=-1, label="Seed (-1 = случайный)", precision=0)
                        last_seed_btn = gr.Button("🎯 Последний Seed", variant="secondary")
                        rnd_seed_btn = gr.Button("🎲 Сброс (-1)", variant="secondary")
                    with gr.Row():
                        hires_chk = gr.Checkbox(value=False, label="🔍 Включить Hires. fix (Апскейл)")
                        hires_scale_slider = gr.Slider(minimum=1.2, maximum=2.0, value=1.5, step=0.1, label="Множитель Hires. fix")

                    apply_btn = gr.Button("🚀 Применить в Forge Neo (Рендер и сохранение в outputs/)", variant="primary")
                    forge_result_status = gr.Textbox(label="Статус рендера и сохранения", value="Ожидание отправки...", interactive=False)
                    forge_preview = gr.Gallery(label="Сгенерированные картинки (сохраняются в папку outputs/)", columns=2, height=380, object_fit="contain")

        with gr.Tab("⚙️ Настройки"):
            gr.Markdown("### Системные настройки и личные инструкции для Qwen (сохраняются в `settings.json`)")
            set_forge_url = gr.Textbox(value=APP_SETTINGS["forge_url"], label="URL Forge Neo API")
            set_tags_dir = gr.Textbox(value=APP_SETTINGS["tags_dir"], label="Путь к папке со словарями danbooru.csv / e621.csv")
            with gr.Row():
                set_num_ctx = gr.Slider(minimum=2048, maximum=16384, value=APP_SETTINGS["num_ctx"], step=512, label="Размер контекста Ollama (num_ctx)")
                set_default_w = gr.Slider(minimum=0.1, maximum=1.5, value=APP_SETTINGS["default_lora_weight"], step=0.05, label="Вес LoRA по умолчанию")
                set_unload_sec = gr.Slider(minimum=0, maximum=300, value=APP_SETTINGS["forge_unload_sec"], step=10, label="Автовыгрузка Forge Neo (сек, 0=выкл)")
                set_auto_meta = gr.Checkbox(value=APP_SETTINGS["auto_save_metadata"], label="Вшивать PNG-метаданные")
            set_nsfw_msg = gr.Textbox(value=APP_SETTINGS["nsfw_instruction"], label="🌶️ Послание для Qwen в режиме NSFW", lines=4)
            set_global_msg = gr.Textbox(value=APP_SETTINGS["global_instruction"], label="🌐 Общее послание для Qwen (работает всегда)", lines=3)
            set_banned_words = gr.Textbox(value=APP_SETTINGS["banned_words"], label="🚫 Всегда добавлять в Negative Prompt", lines=2)
            save_set_btn = gr.Button("💾 Сохранить настройки", variant="primary")
            save_set_status = gr.Textbox(label="Статус сохранения", interactive=False)

        with gr.Tab("📜 История и Избранное"):
            with gr.Row():
                hist_search = gr.Textbox(label="Поиск по истории промптов", placeholder="Введи слово для поиска...", scale=3)
                hist_refresh_btn = gr.Button("🔄 Обновить историю", variant="secondary", scale=1)
            history_box = gr.Textbox(label="Последние генерации (history.json)", value=get_history_display(), lines=22, interactive=False)

        with gr.Tab("🏆 Достижения и Статистика"):
            with gr.Row():
                stats_refresh_btn = gr.Button("🔄 Обновить статистику и ачивки", variant="secondary")
            with gr.Row():
                achievements_box = gr.Textbox(label="Твои достижения в студии", value=format_achievements(), lines=15, interactive=False)
                stats_box = gr.Textbox(label="Сводка текущей сессии", value=get_session_stats_report(), lines=15, interactive=False)

    sync_btn.click(fn=sync_with_forge, inputs=[], outputs=[forge_status, engine_select, lora_dropdown, lora_gallery, steps_slider, cfg_slider, clip_slider])
    lora_gallery.select(fn=on_gallery_select, inputs=[lora_dropdown], outputs=[lora_dropdown])
    lora_dropdown.change(fn=inspect_selected_loras, inputs=[lora_dropdown], outputs=[lora_inspector_box])
    lucky_btn.click(fn=generate_random_idea, inputs=[rating_radio, subject_radio], outputs=[idea_input])
    secret_btn.click(fn=check_secret_command, inputs=[idea_input], outputs=[status_box, achievements_box])
    booster_btn.click(fn=apply_style_booster, inputs=[idea_input, booster_dropdown], outputs=[idea_input])
    submit_btn.click(fn=generate_prompts, inputs=[idea_input, engine_select, creativity_slider, quality_checkbox, detail_radio, lora_mode_radio, lora_dropdown, rating_radio, subject_radio, steps_slider, cfg_slider, clip_slider, madness_chk], outputs=[pos_output, neg_output, settings_output, status_box, clip_tokens_box, achievements_box])
    pos_output.change(fn=count_clip_tokens, inputs=[pos_output], outputs=[clip_tokens_box])
    fav_btn.click(fn=add_to_favorites, inputs=[pos_output, neg_output], outputs=[status_box])
    mutate_btn.click(fn=mutate_prompt, inputs=[pos_output], outputs=[pos_output])
    refine_btn.click(fn=refine_existing_prompt, inputs=[pos_output, edit_input, engine_select], outputs=[pos_output, helper_output])
    translate_btn.click(fn=translate_prompt_to_ru, inputs=[pos_output], outputs=[helper_output])
    critic_btn.click(fn=critique_prompt_art, inputs=[pos_output], outputs=[helper_output])
    last_seed_btn.click(fn=lambda: FORGE_STATE.get("last_seed", -1), inputs=[], outputs=[seed_input])
    rnd_seed_btn.click(fn=lambda: -1, inputs=[], outputs=[seed_input])
    apply_btn.click(fn=send_to_forge, inputs=[pos_output, neg_output, engine_select, aspect_radio, steps_slider, cfg_slider, clip_slider, batch_slider, seed_input, hires_chk, hires_scale_slider], outputs=[forge_preview, forge_result_status, achievements_box])
    save_set_btn.click(fn=save_settings_ui, inputs=[set_forge_url, set_tags_dir, set_num_ctx, set_default_w, set_unload_sec, set_auto_meta, set_nsfw_msg, set_global_msg, set_banned_words], outputs=[save_set_status])
    hist_refresh_btn.click(fn=get_history_display, inputs=[hist_search], outputs=[history_box])
    hist_search.change(fn=get_history_display, inputs=[hist_search], outputs=[history_box])
    stats_refresh_btn.click(fn=lambda: (format_achievements(), get_session_stats_report()), inputs=[], outputs=[achievements_box, stats_box])
    app.load(fn=None, inputs=None, outputs=None, js=TYPEWRITER_JS)

if __name__ == "__main__":
    allowed = [p for p in [r"C:\Users\user\Desktop\ai\SD_FORGE_NEO\models\Lora"] if os.path.exists(p)]
    app.launch(inbrowser=True, theme=gr.themes.Monochrome(), css=CUSTOM_CSS, allowed_paths=allowed)
