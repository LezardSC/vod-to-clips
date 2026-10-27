"""Language setting (`FACTORY_LANG=en|fr`, default en): the messages the person running the factory reads, and
the language the streamer streams in for VODs prepared from now on (Whisper transcribes in it, the clips are written
in it). A prepared VOD keeps the language it was transcribed in (`WorkDir.language()`), whatever the setting later.
"""

import os


def lang() -> str:
    return "fr" if os.environ.get("FACTORY_LANG", "en").strip().lower() == "fr" else "en"


def tr(fr: str, en: str) -> str:
    return en if lang() == "en" else fr
