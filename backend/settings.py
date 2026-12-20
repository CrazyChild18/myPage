"""Process configuration. Only local development reads .env."""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent


if os.getenv("PYTHON_DOTENV_DISABLED") != "1":
    load_dotenv(PROJECT_DIR / ".env", override=False)


def project_path(value, default):
    path = Path(value) if value else Path(default)
    return path if path.is_absolute() else PROJECT_DIR / path


DIST_DIR = project_path(os.environ.get("DIST_DIR"), PROJECT_DIR / "frontend/dist/build/h5")
UPLOAD_DIR = project_path(os.environ.get("UPLOAD_DIR"), BASE_DIR / "uploads")
AMAP_WEB_SERVICE_KEY = os.environ.get("AMAP_WEB_SERVICE_KEY", "")
TENCENT_MAP_SERVICE_KEY = os.environ.get("TENCENT_MAP_SERVICE_KEY") or os.environ.get(
    "TENCENT_MAP_KEY", ""
)
TENCENT_MAP_SERVICE_SK = os.environ.get("TENCENT_MAP_SERVICE_SK", "").strip()
TENCENT_MAP_JS_KEY = os.environ.get("TENCENT_MAP_JS_KEY", "")
GOOGLE_MAPS_BROWSER_KEY = os.environ.get("GOOGLE_MAPS_BROWSER_KEY", "")
GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY") or os.environ.get(
    "GOOGLE_PLACES_API_KEY", ""
)
DEFAULT_DOMESTIC_MAP_PROVIDER = (
    os.environ.get("DEFAULT_DOMESTIC_MAP_PROVIDER", "tencent").strip().lower()
)
if DEFAULT_DOMESTIC_MAP_PROVIDER not in {"amap", "tencent"}:
    DEFAULT_DOMESTIC_MAP_PROVIDER = "tencent"

ENABLE_AMAP = os.environ.get("ENABLE_AMAP") == "1"
if not ENABLE_AMAP:
    DEFAULT_DOMESTIC_MAP_PROVIDER = "tencent"
GOOGLE_MAPS_BROWSER_KEY = GOOGLE_MAPS_BROWSER_KEY or os.getenv("VITE_GOOGLE_MAPS_BROWSER_KEY", "")
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
DEFAULT_OWNER_ID = "user-bootstrap"
DEFAULT_OWNER_NAME = "旅行者"
