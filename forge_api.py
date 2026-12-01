import os
import re
import json
import base64
import threading
from datetime import datetime
from io import BytesIO
from PIL import Image, PngImagePlugin
import requests
import gradio as gr
from config import APP_SETTINGS, LOG, FORGE_STATE, ASPECT_RATIOS, ENGINE_PRESETS, OUTPUTS_DIR
from lora_and_tags import extract_info_from_lora, is_lora_compatible
from extras import unlock_achievement, format_achievements

FORGE_UNLOAD_TIMER = None

def schedule_forge_unload(forge_url, delay_sec=60):
    global FORGE_UNLOAD_TIMER
    if FORGE_UNLOAD_TIMER is not None:
        FORGE_UNLOAD_TIMER.cancel()

    def _unload():
        try:
            requests.post(f"{forge_url}/sdapi/v1/unload-checkpoint", timeout=10)
            LOG.info(f"Веса модели выгружены из памяти Forge Neo после {delay_sec} сек. простоя.")
        except Exception as e:
            LOG.warning(f"Не удалось выгрузить веса Forge Neo: {e}")

    FORGE_UNLOAD_TIMER = threading.Timer(delay_sec, _unload)
    FORGE_UNLOAD_TIMER.daemon = True
    FORGE_UNLOAD_TIMER.start()

def sync_with_forge():
    forge_url = APP_SETTINGS.get("forge_url", "http://127.0.0.1:7860")
    try:
        opt_resp = requests.get(f"{forge_url}/sdapi/v1/options", timeout=4)
        opt_resp.raise_for_status()
        checkpoint = opt_resp.json().get("sd_model_checkpoint", "Неизвестная модель")

        try:
            requests.post(f"{forge_url}/sdapi/v1/refresh-loras", timeout=4)
        except Exception:
            LOG.warning("Не удалось вызвать refresh-loras (игнорируем)")

        loras_resp = requests.get(f"{forge_url}/sdapi/v1/loras", timeout=6)
        loras_resp.raise_for_status()
        loras_raw = loras_resp.json()

        parsed_loras = {}
        compatible_names = []
        gallery_items = []
        gallery_names = []

        for item in loras_raw:
            name = item.get("name")
            if name:
                info = extract_info_from_lora(item)
                parsed_loras[name] = info
                if is_lora_compatible(info, checkpoint):
                    compatible_names.append(name)
                    if info.get("preview"):
                        caption = f"{name} [{info['base_model']}]"
                        gallery_items.append((info["preview"], caption))
                        gallery_names.append(name)

        FORGE_STATE["connected"] = True
        FORGE_STATE["checkpoint"] = checkpoint
        FORGE_STATE["loras"] = parsed_loras
        FORGE_STATE["compatible_names"] = compatible_names
        FORGE_STATE["gallery_names"] = gallery_names

        ckpt_lower = checkpoint.lower()
        if "inpaint" in ckpt_lower:
            detected_engine = "Инпейнт (Inpaint — замена и докраска)"
            default_steps, default_cfg, default_clip = 28, 6.5, 1
        elif "pony" in ckpt_lower:
            detected_engine = "Pony Diffusion (Booru + Score теги)"
            default_steps, default_cfg, default_clip = 28, 6.0, 2
        elif any(k in ckpt_lower for k in ["anima", "illustrious", "animagine", "noob", "anime"]):
            detected_engine = "Anima / Illustrious / NoobAI (Чистый Danbooru)"
            default_steps = 12 if "turbo" in ckpt_lower else 24
            default_cfg = 2.5 if "turbo" in ckpt_lower else 5.0
            default_clip = 2
        elif "flux" in ckpt_lower:
            detected_engine = "Flux / Midjourney (Подробный текст)"
            default_steps = 8 if "schnell" in ckpt_lower else 22
            default_cfg, default_clip = 1.0, 1
        elif any(k in ckpt_lower for k in ["xl", "sdxl", "juggernaut", "realism"]):
            detected_engine = "SDXL (Реализм и Арт — теги + фразы)"
            default_steps, default_cfg, default_clip = 28, 6.0, 1
        else:
            detected_engine = "SD 1.5 (Классика — теги с весами)"
            default_steps, default_cfg, default_clip = 25, 7.5, 2

        LOG.info(f"Синхронизация: модель='{checkpoint}', совместимых LoRA={len(compatible_names)}/{len(parsed_loras)}")

        status_text = (
            f"🟢 Подключено к Forge Neo!\n"
            f"• Активная модель: {checkpoint}\n"
            f"• Совместимых LoRA: {len(compatible_names)} из {len(parsed_loras)} (архитектура: {detected_engine})"
        )
        return status_text, detected_engine, gr.update(choices=compatible_names, value=[]), gallery_items, default_steps, default_cfg, default_clip

    except Exception as e:
        FORGE_STATE["connected"] = False
        LOG.error(f"Ошибка подключения к Forge Neo: {e}")
        err = f"🔴 Не удалось подключиться к {forge_url}\nУбедись, что Forge Neo запущен с флагом --api.\nОшибка: {e}"
        return err, gr.update(), gr.update(), [], gr.update(), gr.update(), gr.update()

def send_to_forge(pos_prompt, neg_prompt, target_engine, aspect_label, user_steps, user_cfg, user_clip_skip, batch_count, seed_val, hires_enabled, hires_scale):
    if not pos_prompt or not pos_prompt.strip() or pos_prompt.startswith("Введи идею") or pos_prompt.startswith("⏳"):
        return [], "❌ Сначала сгенерируй промпт!", format_achievements()

    if int(batch_count) >= 4:
        unlock_achievement("batch_lord")

    clean_pos = re.sub(r'(?<!<)\blora:([^\s,>]+)(?!>)', r'<lora:\1:0.8>', pos_prompt)
    width, height = ASPECT_RATIOS.get(aspect_label, (1024, 1024))

    last = FORGE_STATE["last_params"]
    if not last:
        default_api = ENGINE_PRESETS[target_engine]["api_params"]
        sampler_name = default_api["sampler_name"]
        scheduler = default_api["scheduler"]
    else:
        sampler_name = last["sampler_name"]
        scheduler = last["scheduler"]

    final_cfg = 1.0 if target_engine == "Flux / Midjourney (Подробный текст)" else float(user_cfg)

    payload = {
        "prompt": clean_pos,
        "negative_prompt": neg_prompt,
        "steps": int(user_steps),
        "cfg_scale": final_cfg,
        "width": width,
        "height": height,
        "sampler_name": sampler_name,
        "scheduler": scheduler,
        "n_iter": int(batch_count),
        "batch_size": 1,
        "seed": int(seed_val),
        "save_images": True,
        "override_settings": {"CLIP_stop_at_last_layers": int(user_clip_skip)}
    }

    if hires_enabled:
        payload["enable_hr"] = True
        payload["hr_scale"] = float(hires_scale)
        payload["hr_upscaler"] = "Latent"
        payload["denoising_strength"] = 0.55

    forge_url = APP_SETTINGS.get("forge_url", "http://127.0.0.1:7860")
    LOG.info(f"Отправка в Forge Neo: {width}x{height}, batch={int(batch_count)}, seed={int(seed_val)}, sampler={sampler_name}, scheduler={scheduler}")

    global FORGE_UNLOAD_TIMER
    if FORGE_UNLOAD_TIMER is not None:
        FORGE_UNLOAD_TIMER.cancel()
    try:
        requests.post(f"{forge_url}/sdapi/v1/reload-checkpoint", timeout=30)
    except Exception:
        pass

    try:
        resp = requests.post(f"{forge_url}/sdapi/v1/txt2img", json=payload, timeout=600)
        if resp.status_code != 200:
            LOG.error(f"Forge вернул ошибку {resp.status_code}: {resp.text[:300]}")
            return [], f"❌ Ошибка Forge ({resp.status_code}): {resp.text[:300]}", format_achievements()

        result = resp.json()
        try:
            info_json = json.loads(result.get("info", ""))
            if "seed" in info_json:
                FORGE_STATE["last_seed"] = int(info_json["seed"])
        except Exception:
            pass

        saved_images = []
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        for idx, img_b64 in enumerate(result.get("images", []), start=1):
            image = Image.open(BytesIO(base64.b64decode(img_b64)))
            file_path = os.path.join(OUTPUTS_DIR, f"{timestamp}_{idx:02d}.png")
            if APP_SETTINGS.get("auto_save_metadata", True):
                meta = PngImagePlugin.PngInfo()
                meta.add_text("parameters", f"{clean_pos}\nNegative prompt: {neg_prompt}\nSteps: {int(user_steps)}, Sampler: {sampler_name}, Schedule type: {scheduler}, CFG scale: {final_cfg}, Seed: {FORGE_STATE['last_seed']}, Size: {width}x{height}")
                image.save(file_path, pnginfo=meta)
            else:
                image.save(file_path)
            saved_images.append(image)

        FORGE_STATE["session_stats"]["images"] += len(saved_images)
        unload_delay = int(APP_SETTINGS.get("forge_unload_sec", 60))
        if unload_delay > 0:
            schedule_forge_unload(forge_url, delay_sec=unload_delay)

        LOG.info(f"Сохранено в outputs/: {len(saved_images)} шт. (Seed: {FORGE_STATE['last_seed']})")
        return saved_images, f"✅ Готово! Сохранено {len(saved_images)} шт. в outputs/ (Seed: {FORGE_STATE['last_seed']}, {sampler_name} / {scheduler})", format_achievements()
    except Exception as e:
        LOG.error(f"Сбой отправки в Forge Neo: {e}")
        return [], f"❌ Ошибка отправки в Forge Neo: {e}", format_achievements()
