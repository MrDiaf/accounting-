"""Svenska texter är nycklar. Saknas en översättning visas svenskan."""
import json
from pathlib import Path

LANGUAGES = {"sv": "Svenska", "en": "English", "th": "ไทย"}
_table: dict[str, str] = {}


def mark(text: str) -> str:
    """Märker en text för översättning utan att översätta den ännu."""
    return text


def load(language: str) -> dict[str, str]:
    path = Path(__file__).with_name("translations.json")
    index = {"en": 0, "th": 1}.get(language)
    if index is None:
        return {}
    return {key: pair[index] for key, pair in json.loads(path.read_text("utf-8")).items()}


def set_language(language: str) -> None:
    _table.clear()
    _table.update(load(language))


def tr(text: str, **values) -> str:
    text = _table.get(text, text)
    return text.format(**values) if values else text
