"""Acceso compartido a la cola Draft del sitio."""
from pathlib import Path
import sys

PANEL = Path(__file__).resolve().parents[1] / 'bot_control_panel'
if str(PANEL) not in sys.path:
    sys.path.insert(0, str(PANEL))
from news_drafts import DraftClient, DEFAULT_IMAGE_URL, read_account, required_env, slugify
