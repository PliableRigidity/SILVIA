from __future__ import annotations

import re

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_BULLET_RE = re.compile(r"^\s*[-*•]\s*", re.MULTILINE)
_JSONISH_RE = re.compile(r"^[\[\{].*[\]\}]$", re.DOTALL)
_WHITESPACE_RE = re.compile(r"\s+")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")

# Maximum chars for TTS — keeps synthesis fast (Silero/local TTS is slow on long text)
VOICE_MAX_CHARS = 200


def sanitize_for_speech(text: str, max_sentences: int = 2, max_chars: int = VOICE_MAX_CHARS) -> str:
    """Convert assistant text into clean, natural spoken language.

    max_sentences: cap on number of sentences; <= 0 means NO sentence cap (speak the
      whole reply). Historically defaulted to 2 for slow local TTS — callers that can
      synthesize full replies (e.g. VoiceStudio via /api/voice/synthesize) pass 0.
    max_chars: hard character cap as a safety net; <= 0 means no char cap.
    The markdown/URL/code/JSON cleaning below always runs regardless of the caps.
    """
    if not text:
        return ""

    cleaned = text.strip()
    if _JSONISH_RE.match(cleaned):
        return "I have the result ready."

    cleaned = _CODE_FENCE_RE.sub(" ", cleaned)
    cleaned = _MARKDOWN_LINK_RE.sub(r"\1", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub("the referenced website", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "").replace("*", "").replace("#", "")
    cleaned = cleaned.replace("|", ", ").replace("->", "to").replace("=>", "to").replace("&", "and")
    cleaned = _BULLET_RE.sub("", cleaned)
    cleaned = cleaned.replace("\n", " ")
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip(" ,;")

    # Optional sentence cap (<= 0 disables it, so the full reply is spoken).
    if max_sentences and max_sentences > 0:
        sentences = _SENTENCE_RE.split(cleaned)
        if len(sentences) > max_sentences:
            cleaned = " ".join(sentences[:max_sentences]).strip()
            if not cleaned.endswith((".", "!", "?")):
                cleaned += "."

    # Optional hard char cap — safety net against pathological input (<= 0 disables).
    if max_chars and max_chars > 0 and len(cleaned) > max_chars:
        cut = cleaned[:max_chars].rsplit(" ", 1)[0].strip()
        if not cut.endswith((".", "!", "?")):
            cut += "."
        cleaned = cut

    return cleaned
