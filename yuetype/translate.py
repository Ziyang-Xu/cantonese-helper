"""Translation engines: Baidu (dedicated 粤语 target), Microsoft Translator (yue),
local TranslateGemma (on this Mac, no account, no network), Google (fallback).

Config: ~/.config/yuetype/config.json, e.g.
  {"engine": "baidu", "baidu_appid": "...", "baidu_key": "..."}
  {"engine": "microsoft", "microsoft_key": "...", "microsoft_region": "westeurope"}
  {"engine": "local"}                                   # TranslateGemma via mlx_lm.server on :8090
  {"engine": "local", "local_api": "ollama", "local_url": "http://127.0.0.1:11434",
   "local_model": "translategemma:12b"}                 # ... or via Ollama
Without "engine", the first available engine is used: baidu > microsoft > local (if its
server answers) > google. Start the local server with tools/translategemma_server.sh.
"""
import hashlib
import json
import os
import random
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from opencc import OpenCC

CONFIG_PATH = Path.home() / ".config" / "yuetype" / "config.json"
_s2hk = OpenCC("s2hk")

# UI name -> (needs jyutping, BCP-47 locale for TTS)
LANGS = {
    "粤语": (True, "zh_HK"),
    "Français": (False, "fr_FR"),
    "Deutsch": (False, "de_DE"),
}
# per-engine target language codes
CODES = {
    "baidu": {"粤语": "yue", "Français": "fra", "Deutsch": "de"},
    "microsoft": {"粤语": "yue", "Français": "fr", "Deutsch": "de"},
    "google": {"粤语": "yue", "Français": "fr", "Deutsch": "de"},
    # TranslateGemma: (language name, code) for its prompt. "yue" is not in its official list,
    # but asked for "Cantonese (yue)" it writes colloquial Cantonese (佢、嘅、唔、咗).
    "local": {"粤语": ("Cantonese", "yue"), "Français": ("French", "fr"), "Deutsch": ("German", "de")},
}
ENGINE_NAMES = {"baidu": "百度翻译", "microsoft": "微软翻译", "local": "本机 TranslateGemma", "google": "Google"}
LOCAL_URLS = {"mlx": "http://127.0.0.1:8090", "ollama": "http://127.0.0.1:11434"}


def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text())
    except (OSError, ValueError):
        return {}


def current_engine(cfg=None) -> str:
    cfg = cfg if cfg is not None else load_config()
    if cfg.get("engine") in CODES:
        return cfg["engine"]
    if cfg.get("baidu_appid") and cfg.get("baidu_key"):
        return "baidu"
    if cfg.get("microsoft_key"):
        return "microsoft"
    if _local_up(cfg):
        return "local"
    return "google"


_up_cache = {}


def _local_up(cfg) -> bool:
    """Is the local model server answering? Cached for 30 s (asked on every translation)."""
    api = cfg.get("local_api", "mlx")
    url = cfg.get("local_url") or LOCAL_URLS[api]
    hit = _up_cache.get(url)
    if hit and time.time() - hit[1] < 30:
        return hit[0]
    try:
        urllib.request.urlopen(url + ("/v1/models" if api == "mlx" else "/api/version"), timeout=0.4).read()
        ok = True
    except OSError:
        ok = False
    _up_cache[url] = (ok, time.time())
    return ok


def _post(url, data: bytes, headers=None, timeout=10):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _baidu(text, target, cfg):
    appid, key = cfg["baidu_appid"], cfg["baidu_key"]
    salt = str(random.randint(10000, 99999))
    sign = hashlib.md5(f"{appid}{text}{salt}{key}".encode()).hexdigest()
    body = urllib.parse.urlencode(
        {"q": text, "from": "auto", "to": target, "appid": appid, "salt": salt, "sign": sign}
    ).encode()
    res = _post(
        "https://fanyi-api.baidu.com/api/trans/vip/translate",
        body,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    if "error_code" in res and str(res["error_code"]) != "52000":
        raise RuntimeError(f"百度 {res['error_code']}: {res.get('error_msg')}")
    return "\n".join(item["dst"] for item in res["trans_result"])


def _microsoft(text, target, cfg):
    headers = {"Ocp-Apim-Subscription-Key": cfg["microsoft_key"], "Content-Type": "application/json"}
    if cfg.get("microsoft_region"):
        headers["Ocp-Apim-Subscription-Region"] = cfg["microsoft_region"]
    res = _post(
        f"https://api.cognitive.microsofttranslator.com/translate?api-version=3.0&to={target}",
        json.dumps([{"Text": text}]).encode(),
        headers,
    )
    return res[0]["translations"][0]["text"]


def _google(text, target, cfg):
    key = os.environ.get("GOOGLE_TRANSLATE_API_KEY") or cfg.get("google_api_key")
    if key:
        body = urllib.parse.urlencode({"q": text, "target": target, "format": "text"}).encode()
        res = _post(f"https://translation.googleapis.com/language/translate/v2?key={urllib.parse.quote(key)}", body)
        return res["data"]["translations"][0]["translatedText"]
    qs = urllib.parse.urlencode({"client": "gtx", "sl": "auto", "tl": target, "dt": "t", "q": text})
    req = urllib.request.Request(
        f"https://translate.googleapis.com/translate_a/single?{qs}", headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        body = json.load(r)
    return "".join(seg[0] for seg in body[0] if seg and seg[0])


def _source_lang(text):
    if re.search(r"[\u3400-\u9fff]", text):
        return "Chinese", "zh"
    t = text.lower()
    if re.search(r"[äöüß]", t):
        return "German", "de"
    if re.search(r"[àâçéèêëîïôûùœ]", t) or re.search(r"\b(le|la|les|des|est|une|je|vous|pas)\b", t):
        return "French", "fr"
    return "English", "en"


def _local(text, target, cfg):
    """TranslateGemma with the prompt from its model card (the model is trained on it)."""
    (tl, tc), (sl, sc) = target, _source_lang(text)
    prompt = (f"You are a professional {sl} ({sc}) to {tl} ({tc}) translator. Your goal is to accurately "
              f"convey the meaning and nuances of the original {sl} text while adhering to {tl} grammar, "
              f"vocabulary, and cultural sensitivities.\nProduce only the {tl} translation, without any "
              f"additional explanations or commentary. Please translate the following {sl} text into {tl}:"
              f"\n\n\n{text}")
    api = cfg.get("local_api", "mlx")
    url = cfg.get("local_url") or LOCAL_URLS[api]
    turn = f"<start_of_turn>user\n{prompt}<end_of_turn>\n<start_of_turn>model\n"
    if api == "ollama":
        body = {"model": cfg.get("local_model", "translategemma:12b"), "prompt": turn, "raw": True,
                "stream": False, "keep_alive": "30m", "options": {"temperature": 0, "num_predict": 1024}}
        out = _post(url + "/api/generate", json.dumps(body).encode(), {"Content-Type": "application/json"},
                    timeout=120)["response"]
    else:  # mlx_lm.server: raw Gemma turn format (its tokenizer adds <bos>)
        body = {"prompt": turn, "max_tokens": 1024, "temperature": 0, "stop": ["<end_of_turn>"]}
        out = _post(url + "/v1/completions", json.dumps(body).encode(), {"Content-Type": "application/json"},
                    timeout=120)["choices"][0]["text"]
    out = re.sub(r"<[^>\s]*(turn|eos|bos)[^>]*>", "", out).strip()
    if not out:
        raise RuntimeError("TranslateGemma 返回为空")
    return out


_ENGINES = {"baidu": _baidu, "microsoft": _microsoft, "local": _local, "google": _google}


def translate(text: str, lang: str) -> str:
    cfg = load_config()  # re-read each time so editing the config takes effect without restarting
    engine = current_engine(cfg)
    out = _ENGINES[engine](text, CODES[engine][lang], cfg)
    if LANGS[lang][0]:
        out = _s2hk.convert(out)  # Baidu returns Simplified; make sure it's Traditional (HK)
    return out
