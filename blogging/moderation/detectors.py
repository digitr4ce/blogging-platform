import re
from pathlib import Path

import nh3
from better_profanity import profanity

_WORD_LISTS_LOADED = False
_TRIE = set()


def _load_word_lists():
    global _WORD_LISTS_LOADED
    if _WORD_LISTS_LOADED:
        return
    # better_profanity ships its own default list + internal leet char_map (a->@4, o->0@, e->3, s->$5 etc.)
    # No separate LEET_MAP needed - VaryingString handles leet via CHARS_MAPPING. We only extend with custom.txt.
    profanity.load_censor_words()
    base = Path(__file__).parent / "censor_lists"
    words = set()
    custom_words_path = base / "custom.txt"
    if custom_words_path.exists():
        for line in custom_words_path.read_text().splitlines():
            cleaned_word = line.strip().lower()
            if not cleaned_word or cleaned_word.startswith("#"):
                continue
            cleaned_word = re.sub(r"[^a-z0-9]", "", cleaned_word)
            if cleaned_word:
                words.add(cleaned_word)
    if words:
        _TRIE.update(words)
        profanity.add_censor_words(list(words))
    _WORD_LISTS_LOADED = True


def _normalize(text: str) -> str:
    text = nh3.clean(text or "")
    text = text.lower()
    # collapse repeated chars: hellooo -> helo (keep 2 max) - still needed, better_profanity doesn't do this
    return re.sub(r"(.)\1{2,}", r"\1\1", text)


def censor_score(text: str) -> float:
    """Return 0.0-1.0. 1.0 if any exact word-list hit, 0.6 fuzzy, 0.0 clean."""
    _load_word_lists()
    if not text or not text.strip():
        return 0.0
    normalized_text = _normalize(text)
    if not normalized_text.strip():
        return 0.0

    # better_profanity fast check
    if profanity.contains_profanity(normalized_text):
        return 1.0

    # direct trie substring check (normalized)
    for censored_word in _TRIE:
        if censored_word in normalized_text:
            # ensure word boundary-ish: not part of longer word penalty lower
            return 1.0

    # fuzzy: check without spaces
    nospace = re.sub(r"[^a-z0-9]", "", normalized_text)
    for censored_word in _TRIE:
        if censored_word in nospace:
            return 0.6

    return 0.0
