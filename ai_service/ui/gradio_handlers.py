"""
ai_service/ui/gradio_handlers.py — Gradio UI formatting and lazy inference handlers.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

try:
    import spaces
except ImportError:
    class MockSpaces:
        @staticmethod
        def GPU(fn=None, *args, **kwargs):
            if callable(fn):
                return fn

            def wrapper(func):
                return func

            return wrapper

    spaces = MockSpaces()

logger = logging.getLogger("smart_farming_app")

AI_SERVICE_DIR = Path(__file__).resolve().parent.parent
SAMPLE_DIR = AI_SERVICE_DIR / "sample_images"
SAMPLE_MAP = [
    ("Tomato — Early Blight", str(SAMPLE_DIR / "tomato_early_blight.jpg")),
    ("Potato — Early Blight", str(SAMPLE_DIR / "potato_early_blight.jpg")),
    ("Cotton — Target Spot", str(SAMPLE_DIR / "cotton_target_spot.jpg")),
    ("Groundnut — Leaf Spot", str(SAMPLE_DIR / "groundnut_leaf_spot.jpg")),
    ("Pepper Bell — Bacterial Spot", str(SAMPLE_DIR / "pepper_bacterial_spot.jpg")),
]
VALID_SAMPLE_EXAMPLES = [[path] for _label, path in SAMPLE_MAP if Path(path).exists()]

DISEASE_CHOICES_BY_CROP = {
    "Tomato": [
        "Early Blight",
        "Late Blight",
        "Bacterial Spot",
        "Leaf Mold",
        "Septoria Leaf Spot",
        "Spider Mites",
        "Target Spot",
        "Tomato Mosaic Virus",
        "Tomato Yellow Leaf Curl Virus",
        "Burn Leaf",
        "Deficiency of Phosphorus/Magnesium",
        "Wealth Leaf",
        "Healthy",
    ],
    "Cotton": [
        "Alternaria Leaf Spot",
        "Bacterial Blight",
        "Cercospora Leaf Spot",
        "Curl Virus",
        "Fusarium Wilt",
        "Leaf Reddening",
        "Powdery Mildew",
        "Target Spot",
        "Verticillium Wilt",
        "Healthy",
    ],
    "Groundnut": [
        "Early Leaf Spot",
        "Late Leaf Spot",
        "Rust",
        "Alternaria Leaf Spot",
        "Nutrition Deficiency",
        "Rosette",
        "Leaf Spot",
        "Healthy",
    ],
    "Potato": [
        "Early Blight",
        "Late Blight",
        "Bacteria",
        "Fungi",
        "Nematode",
        "Pest",
        "Virus",
        "Healthy",
    ],
    "Pepper Bell": [
        "Bacterial Spot",
        "Blossom End Rot",
        "Burn",
        "Cercospora Leaf Spot",
        "Edema",
        "Leaf Curl",
        "Mosaic Virus",
        "Nutrition Deficiency",
        "Powdery Mildew",
        "Healthy",
    ],
    "Pest": [
        "Aphid",
        "Army Worm",
        "Leaf Miner",
        "Spider Mite",
        "Thrips",
    ],
}


def format_vision_markdown(res: dict[str, Any]) -> str:
    """Formats raw vision pipeline dictionary into an informative Markdown card."""
    if not res or not isinstance(res, dict):
        return "### ⚠️ Inference Error\nNo output returned from the vision pipeline."

    prep_status = res.get("status", {}).get("preprocessing", "")
    if prep_status != "completed":
        err_msg = res.get("error_message", "Image validation failed.")
        img_info = res.get("image", {})
        blur = img_info.get("blur_score")
        bright = img_info.get("brightness_score")
        blur_str = f"{blur:.1f}" if blur is not None else "N/A"
        bright_str = f"{bright:.1f}" if bright is not None else "N/A"
        return f"""### ❌ Leaf Image Quality Check Failed
**Issue Detected:** {err_msg}

**Diagnostic Metrics:**
- **Sharpness Score (Laplacian Variance):** `{blur_str}` *(Pass threshold: > 50.0)*
- **Brightness Score:** `{bright_str}` *(Pass range: 40.0 – 240.0)*

💡 **Photography Tip for Farmers:**
*Hold your smartphone camera steady ~15 cm from a single leaf in bright, indirect daylight.*
"""

    crop_info = res.get("crop", {})
    crop_name = crop_info.get("label", "Unknown")
    crop_conf = crop_info.get("confidence") or 0.0
    crop_rating = (crop_info.get("confidence_rating") or "normal").capitalize()

    dis_info = res.get("disease", {})
    dis_name = dis_info.get("label", "Unknown")
    dis_conf = dis_info.get("confidence") or 0.0
    dis_rating = (dis_info.get("confidence_rating") or "normal").capitalize()
    is_uncertain = dis_info.get("is_uncertain", False) or (dis_conf < 0.70 and dis_name.lower() != "healthy")

    sev_info = res.get("severity", {})
    sev_pct = sev_info.get("percent") or sev_info.get("affected_area") or 0.0
    sev_bucket = sev_info.get("bucket", "Healthy" if dis_name.lower() == "healthy" else "Moderate")

    img_info = res.get("image", {})
    blur = img_info.get("blur_score", 0.0) or 0.0
    bright = img_info.get("brightness_score", 0.0) or 0.0

    pests = res.get("pests", [])
    pest_desc = ", ".join([p.get("label", "Insect Pest") for p in pests]) if pests else "None detected"

    timing = res.get("stages", {})
    total_ms = timing.get("total_vision_duration_ms", 0)

    is_healthy = dis_name.lower() == "healthy"
    status_icon = "🌿" if is_healthy else "🦠"

    warning_banner = ""
    if is_uncertain:
        warning_banner = """
> ⚠️ **Low Confidence Notice (< 70%)**: This scan has been flagged for agronomist expert verification.
> Before applying chemical treatments, please confirm with your local Krishi Vigyan Kendra (KVK).
"""

    return f"""### {status_icon} Diagnostic Assessment: **{crop_name}** — **{dis_name}**
{warning_banner}
<div class="table-responsive-wrapper">

| Analysis Stage | Diagnostic Output | Confidence / Rating |
| :--- | :--- | :--- |
| **Identified Crop** | **{crop_name}** | `{crop_conf * 100:.1f}%` ({crop_rating}) |
| **Disease Diagnosis** | **{dis_name}** | `{dis_conf * 100:.1f}%` ({dis_rating}) |
| **Severity Assessment** | **{sev_bucket}** | `{sev_pct:.1f}%` affected leaf area |
| **Pest Infestation** | **{pest_desc}** | Ultralytics YOLOv8 scan |

</div>

#### 🔍 Quality & Preprocessing Metrics
- **Laplacian Sharpness:** `{blur:.1f}` *(Threshold: > 50.0 — Pass)*
- **Luminance Brightness:** `{bright:.1f}` *(Range: 40 – 240 — Pass)*
- **Leaf Localization:** ✅ Confirmed single leaf in ROI
- **Total Pipeline Latency:** `{total_ms} ms`
"""


def format_advisory_markdown(
    adv: dict[str, Any],
    crop: str,
    disease: str,
    confidence: float,
    language: str,
) -> str:
    """Formats structured agronomy advice into clear, actionable cards."""
    if not isinstance(adv, dict) or "error" in adv:
        return f"### ⚠️ Advisory Error\n\n{adv.get('error', 'Unable to generate advisory.')}"

    lang_code = (language or "en").lower().strip()
    if "guj" in lang_code or lang_code == "gu":
        title = f"### 📋 કૃષિ સલાહ અહેવાલ (Agronomic Advisory): **{crop} — {disease}**"
        h_lang = "ગુજરાતી (Gujarati)"
        h1 = "#### 🚨 ૧. તાત્કાલિક પગલાં (Immediate Action)"
        h2 = "#### 💊 ૨. ભલામણ કરેલ ઉપચાર (Recommended Treatment)"
        h3 = "#### 🛡️ ૩. રોગ અટકાવવાના ઉપાયો (Cultural & Organic Prevention)"
        h4 = "#### 👁️ ૪. ખેતર નિરીક્ષણ પદ્ધતિ (Field Monitoring Protocol)"
        h_safe = "⚠️ **સત્તાવાર સુરક્ષા સૂચના (Official Safety Notice)**:"
        h_src = "સંદર્ભ અને સ્ત્રોતો (Sources):"
    elif "hin" in lang_code or lang_code == "hi":
        title = f"### 📋 कृषि सलाह रिपोर्ट (Agronomic Advisory): **{crop} — {disease}**"
        h_lang = "हिन्दी (Hindi)"
        h1 = "#### 🚨 १. त्वरित कदम (Immediate Action)"
        h2 = "#### 💊 २. अनुशंसित उपचार (Recommended Treatment)"
        h3 = "#### 🛡️ ३. रोकथाम एवं बचाव के उपाय (Cultural & Organic Prevention)"
        h4 = "#### 👁️ ४. फसल निगरानी प्रोटोकॉल (Field Monitoring Protocol)"
        h_safe = "⚠️ **आधिकारिक सुरक्षा सूचना (Official Safety Notice)**:"
        h_src = "संदर्भ एवं स्रोत (Sources):"
    else:
        title = f"### 📋 Agronomic Advisory Report: **{crop} — {disease}**"
        h_lang = "English"
        h1 = "#### 🚨 1. Immediate Action"
        h2 = "#### 💊 2. Recommended Chemical & Biological Treatment"
        h3 = "#### 🛡️ 3. Cultural & Organic Prevention"
        h4 = "#### 👁️ 4. Field Monitoring Protocol"
        h_safe = "⚠️ **Official Safety Notice**:"
        h_src = "Sources:"

    immediate = adv.get("immediate_action", "Isolate infected plants and monitor closely.")
    treatment = adv.get("treatment", "Consult your local KVK for verified chemical sprays.")
    prevention = adv.get("prevention", "Maintain field sanitation and clean equipment between plots.")
    monitoring = adv.get("monitoring", "Inspect leaf underside every 48 hours.")
    disclaimer = adv.get("safety_disclaimer", "Always consult an agriculture officer before applying chemical pesticides.")
    sources = ", ".join(adv.get("sources", ["ICAR / KVK Agronomic Guidelines"]))

    return f"""{title}
**Target Language:** `{h_lang}` | **Diagnosis Confidence:** `{confidence * 100:.1f}%`

---

{h1}
{immediate}

{h2}
{treatment}

{h3}
{prevention}

{h4}
{monitoring}

---
> {h_safe}
> {disclaimer}

*{h_src} {sources}*
"""


@spaces.GPU
def _spaces_gpu_startup():
    """Hugging Face ZeroGPU static detection hook."""
    return True


def _run_advisory_core(crop: str, disease: str, confidence: float, language: str):
    """Executes advisory lookup and synthesis on CPU."""
    from routers.advisory import AdvisoryRequest, advise

    req = AdvisoryRequest(crop=crop, disease=disease, confidence=confidence, language=language)
    res = advise(req)
    md = format_advisory_markdown(res, crop, disease, confidence, language)
    return md, res


@spaces.GPU(duration=25)
def _run_advisory_gpu(crop: str, disease: str, confidence: float, language: str):
    return _run_advisory_core(crop, disease, confidence, language)


def run_advisory_gradio(crop: str, disease: str, confidence: float, language: str, prefer_cpu: bool = True):
    """Executes advisory lookup and synthesis with resilient CPU fallback."""
    if prefer_cpu:
        try:
            return _run_advisory_core(crop, disease, confidence, language)
        except Exception as exc:
            return f"### ❌ Advisory Generation Error\n`{str(exc)}`", {"error": str(exc)}

    try:
        return _run_advisory_gpu(crop, disease, confidence, language)
    except Exception as exc:
        logger.info("ZeroGPU unavailable or quota reached (%s). Falling back seamlessly to CPU.", exc)
        try:
            md, res = _run_advisory_core(crop, disease, confidence, language)
            if isinstance(md, str):
                md = "💡 *[⚡ Notice: ZeroGPU quota exhausted or unavailable. Completed via CPU fallback]*\n\n" + md
            return md, res
        except Exception as cpu_exc:
            return f"### ❌ Advisory Generation Error\n`{str(cpu_exc)}`", {"error": str(cpu_exc)}


def _run_vision_core(image):
    """Executes multi-stage vision pipeline on CPU."""
    if image is None:
        return "### ⚠️ No Image Provided\nPlease upload a leaf image or click one of the sample images below.", {"error": "No image uploaded"}
    import cv2
    from vision_engine.pipeline import run_vision_pipeline

    image_bgr = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    res = run_vision_pipeline(image_bgr, filename="gradio_test.jpg")
    md = format_vision_markdown(res)
    return md, res


@spaces.GPU(duration=20)
def _run_vision_gpu(image):
    return _run_vision_core(image)


def run_vision_gradio(image, prefer_cpu: bool = True):
    """Executes multi-stage vision pipeline with resilient CPU fallback."""
    if image is None:
        return "### ⚠️ No Image Provided\nPlease upload a leaf image or click one of the sample images below.", {"error": "No image uploaded"}

    if prefer_cpu:
        try:
            return _run_vision_core(image)
        except Exception as exc:
            return f"### ❌ Vision Inference Error\n`{str(exc)}`", {"error": str(exc)}

    try:
        return _run_vision_gpu(image)
    except Exception as exc:
        logger.info("ZeroGPU unavailable or quota reached (%s). Falling back seamlessly to CPU.", exc)
        try:
            md, res = _run_vision_core(image)
            if isinstance(md, str):
                md = "💡 *[⚡ Notice: ZeroGPU quota exhausted or unavailable. Completed via CPU fallback]*\n\n" + md
            return md, res
        except Exception as cpu_exc:
            return f"### ❌ Vision Inference Error\n`{str(cpu_exc)}`", {"error": str(cpu_exc)}


async def run_tts_gradio(text: str, language: str):
    """Synthesizes speech audio using Microsoft Neural regional voices."""
    if not text or not text.strip():
        return None
    lang_code = (language or "gu").lower().strip()
    if "guj" in lang_code or lang_code == "gu":
        lang_code = "gu"
    elif "hin" in lang_code or lang_code == "hi":
        lang_code = "hi"
    else:
        lang_code = "en"

    try:
        import base64
        from routers.tts import TTSRequest, synthesize_speech

        req = TTSRequest(text=text, language=lang_code, speaker="female")
        res = await synthesize_speech(req)
        b64 = res.get("audioContent", "")
        if not b64:
            return None
        raw_bytes = base64.b64decode(b64)
        out_path = Path("/tmp/sample_tts.mp3")
        out_path.write_bytes(raw_bytes)
        return str(out_path)
    except Exception as exc:
        logger.error("TTS generation failed: %s", exc)
        return None


async def run_advisory_audio_gradio(adv_res: dict[str, Any], language: str):
    """Converts complete agronomic advisory into neural speech audio narration."""
    if not adv_res or not isinstance(adv_res, dict) or "error" in adv_res:
        return None

    lang_code = (language or "gu").lower().strip()
    if "guj" in lang_code or lang_code == "gu":
        lang_code = "gu"
        section_titles = {
            "immediate_action": "૧. તાત્કાલિક પગલાં:",
            "treatment": "૨. ભલામણ કરેલ ઉપચાર:",
            "prevention": "૩. રોગ અટકાવવાના ઉપાયો:",
            "monitoring": "૪. ખેતર નિરીક્ષણ પદ્ધતિ:",
            "safety_disclaimer": "સુરક્ષા સૂચના:",
        }
    elif "hin" in lang_code or lang_code == "hi":
        lang_code = "hi"
        section_titles = {
            "immediate_action": "१. त्वरित कदम:",
            "treatment": "२. अनुशंसित उपचार:",
            "prevention": "३. रोकथाम एवं बचाव के उपाय:",
            "monitoring": "४. फसल निगरानी प्रोटोकॉल:",
            "safety_disclaimer": "सुरक्षा सूचना:",
        }
    else:
        lang_code = "en"
        section_titles = {
            "immediate_action": "1. Immediate Action:",
            "treatment": "2. Recommended Treatment:",
            "prevention": "3. Cultural and Organic Prevention:",
            "monitoring": "4. Field Monitoring Protocol:",
            "safety_disclaimer": "Safety Notice:",
        }

    parts = []
    for field in ["immediate_action", "treatment", "prevention", "monitoring"]:
        val = adv_res.get(field)
        if val and isinstance(val, str) and val.strip():
            header = section_titles.get(field, "")
            parts.append(f"{header} {val.strip()}")

    disclaimer = adv_res.get("safety_disclaimer")
    if disclaimer and isinstance(disclaimer, str) and disclaimer.strip():
        disc_clean = re.sub(r"^(?:DISCLAIMER|અસ્વીકરણ|अस्वीकरण)\s*:\s*", "", disclaimer.strip(), flags=re.IGNORECASE)
        parts.append(f"{section_titles.get('safety_disclaimer', '')} {disc_clean}")

    text_to_speak = " ".join(parts).strip()
    if not text_to_speak:
        return None

    return await run_tts_gradio(text_to_speak, lang_code)


def _run_translation_core(text: str, target_lang_name: str) -> str:
    """Translates text from English into Hindi or Gujarati using the multi-engine translation pipeline."""
    if not text or not text.strip():
        return "⚠️ Please enter English text to translate."
    lang_code = "hi" if "hindi" in target_lang_name.lower() else "gu"
    try:
        from routers.translation import translate_texts

        results = translate_texts([text], lang_code)
        return results[0] if results else text
    except Exception as exc:
        logger.error("Core translation error: %s", exc)
        return f"⚠️ Translation Notice: {exc}"


@spaces.GPU(duration=25)
def _run_translation_gpu(text: str, target_lang_name: str) -> str:
    return _run_translation_core(text, target_lang_name)


def run_translation_gradio(text: str, target_lang_name: str, prefer_cpu: bool = True) -> str:
    """Translates text from English into Hindi or Gujarati."""
    if not text or not text.strip():
        return "⚠️ Please enter English text to translate."

    if prefer_cpu:
        try:
            return _run_translation_core(text, target_lang_name)
        except Exception as exc:
            return f"⚠️ Translation Notice: {exc}"

    try:
        return _run_translation_gpu(text, target_lang_name)
    except Exception as exc:
        logger.info("ZeroGPU translation unavailable or quota reached (%s). Falling back seamlessly to CPU.", exc)
        try:
            return _run_translation_core(text, target_lang_name)
        except Exception as cpu_exc:
            return f"⚠️ Translation Notice: {cpu_exc}"


def trigger_zerogpu_startup():
    """Explicitly notifies the ZeroGPU host supervisor of container startup."""
    try:
        zero_cfg = getattr(spaces, "config", None)
        if zero_cfg and getattr(zero_cfg.Config, "zero_gpu", False):
            if hasattr(spaces, "zero") and hasattr(spaces.zero, "startup"):
                try:
                    spaces.zero.startup()
                except Exception as exc:
                    logger.debug("spaces.zero.startup notice: %s", exc)
            if hasattr(spaces, "zero") and hasattr(spaces.zero, "client"):
                if hasattr(spaces.zero.client, "startup_report"):
                    try:
                        spaces.zero.client.startup_report()
                    except Exception as exc:
                        logger.debug("spaces.zero.client.startup_report notice: %s", exc)
    except Exception as exc:
        logger.debug("ZeroGPU startup check notice: %s", exc)
