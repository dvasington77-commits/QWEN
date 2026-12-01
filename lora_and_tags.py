import os
import re
import csv
import json
import glob
from PIL import Image
import ollama
from config import MODEL_NAME, APP_SETTINGS, LOGS_DIR, LOG, FORGE_STATE

TAG_DICTS = {"danbooru": [], "e621": []}

def load_csv_dictionary(filename, max_tags=50000):
    tags_dir = APP_SETTINGS.get("tags_dir", "")
    if not os.path.exists(tags_dir):
        matches = glob.glob(r"C:\Users\user\Desktop\ai\SD_FORGE_NEO\extensions\*\tags")
        if matches:
            tags_dir = matches.pop(0)

    filepath = os.path.join(tags_dir, filename)
    loaded = []
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                reader = csv.reader(f)
                for row in reader:
                    if len(row) >= 3:
                        raw_tag = row.pop(0).strip().replace("_", " ")
                        try:
                            freq = int(row.pop(1))
                        except Exception:
                            freq = 1
                        if len(raw_tag) > 1:
                            loaded.append((raw_tag, freq))
                            if len(loaded) >= max_tags:
                                break
            loaded.sort(key=lambda item: list(item).pop(1), reverse=True)
            LOG.info(f"Словарь {filename} загружен: {len(loaded)} тегов")
        except Exception as e:
            LOG.warning(f"Ошибка загрузки {filename}: {e}")
    return loaded

def reload_dictionaries():
    TAG_DICTS["danbooru"] = load_csv_dictionary("danbooru.csv", 50000)
    TAG_DICTS["e621"] = load_csv_dictionary("e621.csv", 40000)

reload_dictionaries()

def find_lora_preview(base_path):
    for ext in (".preview.png", ".preview.jpg", ".preview.jpeg", ".preview.webp", ".png", ".jpg", ".jpeg", ".webp"):
        candidate = f"{base_path}{ext}"
        if os.path.exists(candidate):
            return candidate
    placeholder_path = os.path.join(LOGS_DIR, "no_preview.png")
    if not os.path.exists(placeholder_path):
        img = Image.new("RGB", (256, 320), color=(42, 45, 52))
        img.save(placeholder_path)
    return placeholder_path

def extract_info_from_lora(lora_item):
    triggers = []
    description = ""
    model_title = ""
    base_model = "Unknown"
    model_tags = []
    preferred_weight = APP_SETTINGS.get("default_lora_weight", 0.8)
    preview_img = None

    meta = lora_item.get("metadata") or {}
    if meta.get("ss_output_name"):
        description = str(meta.get("ss_output_name")).replace("_", " ")

    tag_freq = meta.get("ss_tag_frequency")
    if isinstance(tag_freq, str):
        try:
            tag_freq = json.loads(tag_freq)
        except Exception:
            tag_freq = {}
    if isinstance(tag_freq, dict):
        all_tags = {}
        for dataset_tags in tag_freq.values():
            if isinstance(dataset_tags, dict):
                for tag, count in dataset_tags.items():
                    if isinstance(count, (int, float)):
                        all_tags[tag.strip()] = all_tags.get(tag.strip(), 0) + count
        sorted_tags = sorted(all_tags.items(), key=lambda pair: list(pair).pop(1), reverse=True)
        for pair in sorted_tags[:6]:
            triggers.append(next(iter(pair)))
    lora_path = lora_item.get("path", "")
    if lora_path:
        base_path, _ = os.path.splitext(lora_path)
        preview_img = find_lora_preview(base_path)

        civitai_file = f"{base_path}.civitai.info"
        if os.path.exists(civitai_file):
            try:
                with open(civitai_file, "r", encoding="utf-8") as f:
                    cdata = json.load(f)
                    if cdata.get("baseModel"):
                        base_model = str(cdata["baseModel"])
                    if isinstance(cdata.get("model"), dict) and cdata["model"].get("name"):
                        model_title = str(cdata["model"]["name"])
                    if isinstance(cdata.get("trainedWords"), list):
                        triggers = [str(w) for w in cdata["trainedWords"]] + triggers
                    raw_desc = cdata.get("description") or ""
                    if raw_desc:
                        clean_desc = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', str(raw_desc))).strip()
                        if clean_desc:
                            description = clean_desc[:140]
            except Exception as e:
                LOG.warning(f"Ошибка чтения {civitai_file}: {e}")

        json_file = f"{base_path}.json"
        if os.path.exists(json_file):
            try:
                with open(json_file, "r", encoding="utf-8") as f:
                    jdata = json.load(f)
                    if jdata.get("baseModel") and jdata["baseModel"] != "Unknown":
                        base_model = str(jdata["baseModel"])
                    if jdata.get("activation text"):
                        act_words = [w.strip() for w in jdata["activation text"].split(",") if w.strip()]
                        triggers = act_words + triggers
                    if isinstance(jdata.get("modelTags"), list):
                        model_tags = [str(t) for t in jdata["modelTags"]]
                    pref_w = jdata.get("preferred weight")
                    if isinstance(pref_w, (int, float)) and pref_w > 0:
                        preferred_weight = round(float(pref_w), 2)
                    notes = jdata.get("notes") or jdata.get("description") or ""
                    if notes:
                        clean_notes = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', str(notes))).strip()
                        if clean_notes:
                            description = clean_notes[:140]
            except Exception as e:
                LOG.warning(f"Ошибка чтения {json_file}: {e}")

    seen = set()
    clean_triggers = []
    for t in triggers:
        t_str = str(t).strip()
        norm = t_str.lower().replace("_", " ")
        if t_str and norm not in seen:
            seen.add(norm)
            clean_triggers.append(t_str)

    full_about = " | ".join(filter(None, [model_title, ", ".join(model_tags), description]))
    return {
        "triggers": clean_triggers[:8],
        "description": full_about if full_about else "No description",
        "base_model": base_model,
        "weight": preferred_weight,
        "preview": preview_img
    }

def is_lora_compatible(lora_info, checkpoint_name):
    c_low = checkpoint_name.lower()
    b_low = lora_info.get("base_model", "Unknown").lower()

    if b_low == "unknown":
        return True
    if "anima" in c_low:
        return "anima" in b_low
    if "pony" in c_low:
        return "pony" in b_low
    if any(k in c_low for k in ["illustrious", "noob", "ilxl"]):
        return any(k in b_low for k in ["illustrious", "noob", "pony"])
    if "flux" in c_low:
        return "flux" in b_low
    if any(k in c_low for k in ["xl", "sdxl", "juggernaut", "realism"]):
        return any(k in b_low for k in ["sdxl", "xl", "pony", "illustrious"])
    if "1.5" in c_low or "sd15" in c_low:
        return "1.5" in b_low or "sd 1.5" in b_low
    return True

def search_dictionary_tags(keywords, subject_type):
    dict_key = "e621" if subject_type == "Furry" and TAG_DICTS["e621"] else "danbooru"
    vocab = TAG_DICTS.get(dict_key, [])
    if not vocab or not keywords:
        return []

    found = []
    seen = set()
    for kw in keywords:
        kw_clean = kw.strip().lower()
        if len(kw_clean) < 3:
            continue
        matches_for_kw = 0
        for tag, freq in vocab:
            if kw_clean == tag or f" {kw_clean}" in f" {tag}":
                if tag not in seen:
                    seen.add(tag)
                    found.append(tag)
                    matches_for_kw += 1
                    if matches_for_kw >= 4:
                        break
        if len(found) >= 28:
            break
    return found

def find_matching_loras_by_keywords(user_idea, compatible_names):
    keywords = []
    try:
        resp = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {
                    "role": "system",
                    "content": "Extract 6 to 12 English keywords/tags (nouns, poses, clothing, concepts, styles) describing the user's request. Output ONLY a comma-separated list in English, lowercase."
                },
                {"role": "user", "content": user_idea}
            ],
            options={"temperature": 0.1, "num_predict": 60, "num_ctx": 2048},
            keep_alive=APP_SETTINGS.get("ollama_keep_alive", "10s")
        )
        raw_kw = resp["message"]["content"].lower()
        keywords = [w.strip() for w in raw_kw.split(",") if len(w.strip()) > 2]
    except Exception:
        keywords = [w.strip().lower() for w in re.split(r'[\s,]+', user_idea) if len(w.strip()) > 2]

    stop_words = {"girl", "1girl", "boy", "1boy", "woman", "man", "anime", "dress", "hair", "eyes", "long hair", "solo", "style", "art", "background"}
    keywords = [w for w in keywords if w not in stop_words]

    scored_loras = []
    for name in compatible_names:
        info = FORGE_STATE["loras"].get(name)
        if not info:
            continue

        searchable_items = [t.lower().replace("_", " ") for t in info.get("triggers", [])]
        desc_words = info.get("description", "").lower().replace("_", " ")
        name_clean = name.lower().replace("_", " ")

        score = 0
        for kw in keywords:
            if any(kw == tag or kw in tag for tag in searchable_items):
                score += 3
            elif kw in desc_words or kw in name_clean:
                score += 2

        if score >= 3:
            scored_loras.append((score, name))

    scored_loras.sort(key=lambda item: list(item).pop(0), reverse=True)
    if scored_loras:
        LOG.info(f"Найдены LoRA по словам {keywords}: {scored_loras[:2]}")
    return [list(item).pop(1) for item in scored_loras[:2]], keywords

def build_lora_and_dict_context(selected_loras, lora_mode, user_idea, subject_type, target_engine):
    compatible = FORGE_STATE.get("compatible_names", [])
    matched_names, keywords = find_matching_loras_by_keywords(user_idea, compatible)

    dict_block = ""
    if "Pony" in target_engine or "Anima" in target_engine or "SD 1.5" in target_engine:
        dict_tags = search_dictionary_tags(keywords, subject_type)
        if dict_tags:
            dict_name = "e621" if subject_type == "Furry" else "Danbooru"
            dict_block = f"\nVERIFIED {dict_name} DICTIONARY TAGS FOR THIS SCENE (use these exact tags):\n{', '.join(dict_tags)}\n"

    active_loras = []
    if FORGE_STATE["connected"] and FORGE_STATE["loras"] and lora_mode != "Не использовать LoRA":
        if lora_mode == "Использовать только выбранные вручную":
            active_loras = selected_loras or []
        else:
            active_loras = matched_names

    lora_block = ""
    if active_loras:
        lines = []
        for name in active_loras:
            info = FORGE_STATE["loras"].get(name)
            if info:
                trig_str = ", ".join(info["triggers"]) if info["triggers"] else "none"
                desc_str = info.get("description", "No description")
                lines.append(f"- LoRA '{name}' | Concept: {desc_str} | Triggers to weave into prompt: [{trig_str}]")
        if lines:
            lora_block = (
                "\nACTIVE LORA TRIGGER WORDS:\n"
                "Weave the trigger words of these LoRAs naturally into the prompt description (do NOT write `<lora:...>` yourself, Python will append them automatically):\n"
                + "\n".join(lines)
            )

    return dict_block + lora_block, active_loras