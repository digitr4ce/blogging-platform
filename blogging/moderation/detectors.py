import re
from pathlib import Path

import nh3
from better_profanity import Profanity
from django.core.cache import cache

CUSTOM_WORDS_CACHE_KEY = "moderation:custom_words:v1"
CUSTOM_WORDS_CACHE_TIMEOUT = 3600


def get_custom_words() -> frozenset:
    """Custom censor words from the Django cache, falling back to disk."""
    cached_words = cache.get(CUSTOM_WORDS_CACHE_KEY)
    if cached_words is None:
        custom_words_path = Path(__file__).parent / "censor_lists" / "custom.txt"
        custom_words = set()
        if custom_words_path.exists():
            for line in custom_words_path.read_text().splitlines():
                cleaned_word = line.strip().lower()
                if not cleaned_word or cleaned_word.startswith("#"):
                    continue
                cleaned_word = re.sub(r"[^a-z0-9]", "", cleaned_word)
                if cleaned_word:
                    custom_words.add(cleaned_word)
        cached_words = sorted(custom_words)
        cache.set(CUSTOM_WORDS_CACHE_KEY, cached_words, CUSTOM_WORDS_CACHE_TIMEOUT)
    return frozenset(cached_words)


def _normalize(text: str) -> str:
    text = nh3.clean(text or "")
    text = text.lower()
    return re.sub(r"(.)\1{2,}", r"\1\1", text)


# TODO: I do not think we actually want to censor profanity. Gotta think about this.
def censor_score(text: str) -> float:
    """Return 0.0-1.0. 1.0 if any exact word-list hit, 0.6 fuzzy, 0.0 clean."""
    if not text or not text.strip():
        return 0.0
    normalized_text = _normalize(text)
    if not normalized_text.strip():
        return 0.0

    custom_words = get_custom_words()
    profanity_checker = Profanity()
    profanity_checker.load_censor_words()
    if custom_words:
        profanity_checker.add_censor_words(sorted(custom_words))

    if profanity_checker.contains_profanity(normalized_text):
        return 1.0

    if re.search(r"(.)\1", normalized_text):
        tolerant_pattern = (
            r"(?<![a-z0-9])(?:"
            + "|".join(
                "".join(f"{re.escape(letter)}+" for letter in str(banned_word))
                for banned_word in profanity_checker.CENSOR_WORDSET
            )
            + r")(?![a-z0-9])"
        )
        if re.search(tolerant_pattern, normalized_text):
            return 1.0

    for censored_word in custom_words:
        if censored_word in normalized_text:
            return 1.0

    nospace = re.sub(r"[^a-z0-9]", "", normalized_text)
    for censored_word in custom_words:
        if censored_word in nospace:
            return 0.6

    return 0.0
