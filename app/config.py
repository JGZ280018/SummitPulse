import json
import os
import secrets
import sys
from pathlib import Path
from typing import Any, Dict

if getattr(sys, "frozen", False):
    BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    default_data = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SummitPulse" / "data"
    DATA_DIR = Path(os.environ.get("SUMMITPULSE_DATA_DIR", str(default_data)))
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    DATA_DIR = Path(os.environ.get("SUMMITPULSE_DATA_DIR", str(BASE_DIR / "data")))

DATA_DIR.mkdir(parents=True, exist_ok=True)

SETTINGS_FILE = DATA_DIR / "system_settings.json"
SECRET_KEY_FILE = DATA_DIR / ".secret_key"


def get_or_create_secret_key() -> str:
    env_key = os.environ.get("APP_SECRET_KEY")
    if env_key:
        return env_key
    if SECRET_KEY_FILE.exists():
        return SECRET_KEY_FILE.read_text(encoding="utf-8").strip()
    from cryptography.fernet import Fernet

    new_key = Fernet.generate_key().decode("utf-8")
    SECRET_KEY_FILE.write_text(new_key, encoding="utf-8")
    return new_key


def get_jwt_secret() -> str:
    return os.environ.get("JWT_SECRET", get_or_create_secret_key() + "_jwt")


def load_system_settings() -> Dict[str, Any]:
    defaults = {
        "google_client_id": os.environ.get("GOOGLE_CLIENT_ID", ""),
        "google_client_secret": os.environ.get("GOOGLE_CLIENT_SECRET", ""),
        "google_redirect_uri": os.environ.get("GOOGLE_REDIRECT_URI", ""),
        "llm_api_key": os.environ.get("GEMINI_API_KEY", os.environ.get("LLM_API_KEY", "")),
        "llm_provider": os.environ.get("LLM_PROVIDER", "gemini"),
        "llm_model": os.environ.get("LLM_MODEL", "gemini-2.5-flash"),
        "windy_api_key": os.environ.get("WINDY_API_KEY", ""),
        "public_base_url": os.environ.get("PUBLIC_BASE_URL", ""),
    }
    if SETTINGS_FILE.exists():
        try:
            saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            for k, v in saved.items():
                if v:
                    defaults[k] = v
        except Exception:
            pass

    # Guard against accidental autofill of phone/email into Google OAuth Client ID
    cid = str(defaults.get("google_client_id") or "").strip()
    if cid and not cid.endswith(".apps.googleusercontent.com"):
        defaults["google_client_id"] = ""
        defaults["google_client_secret"] = ""
    return defaults


def save_system_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    current = load_system_settings()
    if "google_client_id" in updates and updates["google_client_id"] is not None:
        raw_cid = str(updates["google_client_id"]).strip()
        if raw_cid and not raw_cid.endswith(".apps.googleusercontent.com"):
            raise ValueError(
                "Google Client ID 格式无效：必须是 Google Cloud 控制台生成的 xxx.apps.googleusercontent.com 凭证（请勿填写手机号或邮箱；若无需开发者直连可留空直接使用免配置日历订阅）"
            )
    allowed_keys = {
        "google_client_id",
        "google_client_secret",
        "google_redirect_uri",
        "llm_api_key",
        "llm_provider",
        "llm_model",
        "windy_api_key",
        "public_base_url",
    }
    for k, v in updates.items():
        if k in allowed_keys and v is not None:
            current[k] = str(v).strip()
    SETTINGS_FILE.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    return current


def mask_secret(val: str) -> str:
    if not val:
        return ""
    if len(val) <= 8:
        return "*" * len(val)
    return f"{val[:4]}...{val[-4:]}"
