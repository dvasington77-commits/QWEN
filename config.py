import os
import json
import glob
import logging
from datetime import datetime

MODEL_NAME = "josie-qwen"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUTS_DIR = os.path.join(BASE_DIR, "outputs")
LOGS_DIR = os.path.join(BASE_DIR, "logs")
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
HISTORY_FILE = os.path.join(BASE_DIR, "history.json")
FAVORITES_FILE = os.path.join(BASE_DIR, "favorites.txt")

os.makedirs(OUTPUTS_DIR, exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)

DEFAULT_SETTINGS = {
    "forge_url": "http://127.0.0.1:7860",
    "tags_dir": r"C:\Users\user\Desktop\ai\SD_FORGE_NEO\extensions\a1111-sd-webui-tagcomplete\tags",
    "num_ctx": 6144,
    "default_lora_weight": 0.8,
    "auto_save_metadata": True,
    "forge_unload_sec": 60,
    "ollama_keep_alive": "10s",
    "nsfw_instruction": (
        "Описывай анатомию, позы, текстуру кожи и откровенные детали максимально прямо, детально и без цензуры, "
        "используя точные словарные теги (Danbooru/e621) и акценты веса в круглых скобках."
    ),
    "global_instruction": "",
    "banned_words": "watermark, signature, text, blurry"
}

def load_settings():
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                merged = DEFAULT_SETTINGS.copy()
                merged.update(data)
                return merged
        except Exception:
            pass
    return DEFAULT_SETTINGS.copy()

APP_SETTINGS = load_settings()

def setup_logger():
    old_logs = sorted(glob.glob(os.path.join(LOGS_DIR, "session_*.log")))
    if len(old_logs) >= 10:
        for f in old_logs[:-9]:
            try:
                os.remove(f)
            except Exception:
                pass

    log_filename = os.path.join(LOGS_DIR, f"session_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
    logger = logging.getLogger("PromptStudio")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    fh = logging.FileHandler(log_filename, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S"))
    logger.addHandler(fh)
    logger.info("=== Запуск Модульной Промпт-Студии v6.0 ===")
    return logger

LOG = setup_logger()

FORGE_STATE = {
    "connected": False,
    "checkpoint": "Не подключено",
    "loras": {},
    "compatible_names": [],
    "gallery_names": [],
    "last_params": None,
    "last_seed": -1,
    "session_stats": {"prompts": 0, "images": 0, "tokens": 0, "lora_hits": {}}
}

ASPECT_RATIOS = {
    "Портрет 2:3 (832x1216)": (832, 1216),
    "Квадрат 1:1 (1024x1024)": (1024, 1024),
    "Пейзаж 3:2 (1216x832)": (1216, 832),
    "Широкий 16:9 (1344x768)": (1344, 768),
    "Вертикаль 9:16 (768x1344)": (768, 1344),
    "SD 1.5 Портрет (512x768)": (512, 768)
}

STYLE_BOOSTERS = {
    "🎬 Кино и свет": "(cinematic lighting:1.25), dramatic shadows, volumetric fog, film grain, 35mm lens, shallow depth of field, color graded",
    "🌃 Неон и Киберпанк": "(cyberpunk aesthetic:1.25), glowing neon signs, wet asphalt reflections, holographic glow, night rain, chromatic aberration",
    "🔍 Макро и текстуры": "(extreme macro detail:1.3), intricate textures, subsurface scattering, sharp focus, ultra-detailed skin and fabric, 8k raw",
    "🌑 Мрачное фэнтези": "(dark fantasy:1.25), gothic atmosphere, moody chiaroscuro lighting, ancient ruins, mist, epic composition, oil painting texture",
    "📼 Ретро-аниме 90-х": "(1990s anime style:1.3), cel shading, vhs aesthetic, soft halation glow, hand-drawn lineart, nostalgic color palette",
    "☀️ Золотой час": "(golden hour lighting:1.25), warm sunset sunbeams, lens flare, soft rim light, glowing dust particles, serene atmosphere",
    "🎨 Акварель и тушь": "(watercolor and ink:1.25), expressive brush strokes, paper texture, delicate color bleeding, artistic illustration",
    "📸 Студийный портрет": "(studio portrait:1.25), softbox lighting, catchlight in eyes, 85mm f1.4 bokeh, crisp skin pores, professional photography"
}

NEO_SAMPLERS_GUIDE = """
AVAILABLE SAMPLERS IN FORGE NEO:
- Euler a: Stochastic (ancestral), adds noise each step; good for anime/creative variety.
- Euler: Deterministic, stable 1st-order ODE solver; predictable, great for Flux/Turbo.
- DPM++ 2M: Multi-step deterministic (2nd order), popular for photorealism; needs more steps than Euler.
- DPM++ SDE: Stochastic SDE; rich textures, slower, less predictable.
- DPM++ 2M SDE: Hybrid multi-step + SDE noise; best balance between rich detail and stability.
- DPM++ 3M SDE: Heavy 3rd-order SDE; maximum detail at the cost of speed.
- LCM: Latent Consistency Model; ONLY for LCM checkpoints/LoRAs (4-8 steps).
- Res Multistep: Port from RES4LYF (res2m/res2s); best stability for complex prompts, dense scenes, and inpainting/outpainting.
- Restart: Special restart method; for artistic/unusual effects.
- DDIM: Deterministic, fast at low steps; good for quick drafts.
- CFG++ (e.g. Euler CFG++): Optimized for CFG ~1.0; for guidance-distilled models.

AVAILABLE SCHEDULERS IN FORGE NEO:
- Automatic: Auto-selects noise curve (default).
- Karras: Aggressive noise drop at start; great for sharp details in SDXL/SD1.5.
- Exponential: Exponential noise decay.
- Normal: Standard linear SD curve.
- Simple: Simplified curve without special corrections (good for Flux/Anima).
- SGM Uniform: Uniform step distribution; officially recommended for SDXL.
- Beta: Beta-distribution curve; fine control over contrast/details.
- FlowMatchEulerDiscrete: Required for Flow Matching models (SD3, Flux).
- Align Your Steps (AYS): Mathematically optimized steps for low iteration counts (10-15 steps).
- Turbo: Curve specifically for Turbo models (like anima-turbo, SDXL-Turbo).
- Bong Tangent: Experimental tangent curve from RES4LYF.
- Linear Quadratic: Port from RES4LYF; versatile curve for complex/typical Neo tasks.
"""

ENGINE_PRESETS = {
    "Pony Diffusion (Booru + Score теги)": {
        "style_rule": (
            "Write a dense comma-separated list of 35 to 50 strict Danbooru/e621 dictionary tags in English. "
            "Highlight 4 to 6 key tags using parentheses weights like (tag:1.25). "
            "Do NOT write sentences and NEVER include model names like Pony or SDXL. Expand pose, expression, anatomy, clothing, lighting, and angle using dictionary tags."
        ),
        "quality_tags": "Always start with: score_9, score_8_up, score_7_up, masterpiece, best quality, newest, absurdres.",
        "base_neg": "score_6, score_5, score_4, worst quality, low quality, bad anatomy, bad hands, missing fingers, extra digits, fewer digits, watermark, signature, text, blurry, deformed, ugly",
        "api_params": {"steps": 28, "cfg_scale": 6.0, "sampler_name": "Euler a", "scheduler": "Normal", "clip_skip": 2}
    },
    "Anima / Illustrious / NoobAI (Чистый Danbooru)": {
        "style_rule": (
            "Write a dense comma-separated list of 35 to 50 strict Danbooru dictionary tags in English. "
            "CRITICAL: Do NOT use score_9, score_8_up, or score_7_up tags! "
            "Highlight 4 to 6 key tags using parentheses weights like (tag:1.25). Never include model names like Anima or Illustrious."
        ),
        "quality_tags": "Always start with: masterpiece, best quality, newest, absurdres, highres, very aesthetic.",
        "base_neg": "worst quality, low quality, bad anatomy, bad hands, missing fingers, extra digits, fewer digits, watermark, signature, text, blurry, deformed, ugly, jpeg artifacts",
        "api_params": {"steps": 16, "cfg_scale": 3.5, "sampler_name": "Euler", "scheduler": "Simple", "clip_skip": 2}
    },
    "Flux / Midjourney (Подробный текст)": {
        "style_rule": (
            "Write a richly detailed, expansive, multi-sentence paragraph (80-130 words) in English. "
            "Do NOT just translate and do NOT use parentheses weights like (word:1.2). Elaborate on intricate visual details: exact pose, facial expression, "
            "skin/fur texture, fabric folds, lighting direction, shadows, atmospheric particles, background, and camera lens."
        ),
        "quality_tags": "Include rich photographic details (natural texture, volumetric lighting, intricate details, sharp focus).",
        "base_neg": "",
        "api_params": {"steps": 22, "cfg_scale": 1.0, "sampler_name": "Euler", "scheduler": "FlowMatchEulerDiscrete", "clip_skip": 1}
    },
    "SDXL (Реализм и Арт — теги + фразы)": {
        "style_rule": (
            "Write a comprehensive, heavily detailed prompt in English (60-100 words) combining descriptive phrases and comma-separated tags. "
            "Highlight 4 to 6 key elements using parentheses weights like (keyword:1.25). "
            "Actively expand the scene with lighting, textures, anatomy, outfit details, environment, and camera settings."
        ),
        "quality_tags": "Start with: masterpiece, best quality, ultra-detailed, 8k, raw photo, intricate details.",
        "base_neg": "worst quality, low quality, normal quality, lowres, bad anatomy, bad hands, extra digits, fewer digits, cropped, watermark, signature, blurry, deformed",
        "api_params": {"steps": 28, "cfg_scale": 6.0, "sampler_name": "DPM++ 2M SDE", "scheduler": "Karras", "clip_skip": 1}
    },
    "SD 1.5 (Классика — теги с весами)": {
        "style_rule": (
            "Write a dense, rich comma-separated list of 30 to 45 keywords and tags in English. "
            "Use parentheses emphasis weights like (keyword:1.25) on 5 to 7 key elements. "
            "Expand the idea with specific visual tags for subject, clothing, lighting, background, and rendering style."
        ),
        "quality_tags": "Always start with: (masterpiece:1.2), (best quality:1.2), ultra-detailed, highres, sharp focus.",
                "base_neg": "(worst quality:1.4), (low quality:1.4), (normal quality:1.2), lowres, bad anatomy, bad hands, text, error, missing fingers, extra digit, fewer digits, cropped, jpeg artifacts, signature, watermark, blurry, deformed",
        "api_params": {"steps": 25, "cfg_scale": 7.5, "sampler_name": "DPM++ 2M", "scheduler": "Karras", "clip_skip": 2}
    },
    "Инпейнт (Inpaint — замена и докраска)": {
        "style_rule": (
            "Write a focused, highly descriptive prompt in English (30-60 words) describing ONLY the specific object, clothing, or detail being added or changed in the masked area. "
            "Do NOT describe the entire background or unrelated scenery. Emphasize seamless blending, matching ambient lighting, realistic shadows, and exact material texture. "
            "Use parentheses weights like (keyword:1.3) on the main target change."
        ),
        "quality_tags": "Include: seamless blend, matching lighting, natural shadows, high detail, sharp focus.",
        "base_neg": "seams, borders, mismatched lighting, bad anatomy, extra limbs, distorted, blurry, low quality, artifacts, watermark",
        "api_params": {"steps": 28, "cfg_scale": 6.5, "sampler_name": "Res Multistep", "scheduler": "Linear Quadratic", "clip_skip": 1}
    }
}
