"""V3.5.2 — speech sanitizer: spoken replies must not be silently truncated.

The /api/voice/synthesize path (Capri spoken replies) was cut to the first 2 sentences by
sanitize_for_speech's default, so a longer answer stopped mid-sentence in audio while the
bubble showed the whole thing. The caps are now parameters; voice_service passes 0 (no
sentence cap) so the full reply is spoken. Markdown/URL/code cleaning still always runs.
"""
from backend.app.services.speech_sanitizer import sanitize_for_speech

FULL = ("A lil psycho with fresh chrome? Sounds like a techy heist with a twist! "
        "How about we hack into their systems and leave a cheeky calling card, choom?")


def test_default_still_caps_to_two_sentences():
    out = sanitize_for_speech(FULL)  # legacy default (browser speech_text callers)
    assert "twist" in out
    assert "hack into their systems" not in out  # 3rd sentence dropped by the 2-sentence cap


def test_no_sentence_cap_keeps_the_whole_reply():
    out = sanitize_for_speech(FULL, max_sentences=0, max_chars=2000)
    assert "hack into their systems" in out
    assert "calling card" in out
    assert out.count("?") + out.count("!") >= 3  # all three sentences present


def test_char_cap_is_a_safety_net_and_disablable():
    long_one = "word " * 1000  # ~5000 chars, no sentence breaks
    assert len(sanitize_for_speech(long_one, max_sentences=0, max_chars=200)) <= 205
    assert len(sanitize_for_speech(long_one, max_sentences=0, max_chars=0)) > 1000


def test_cleaning_still_applies_regardless_of_caps():
    msg = "See **this**: `code` and https://example.com/x for details. Second sentence here. Third one too."
    out = sanitize_for_speech(msg, max_sentences=0, max_chars=0)
    assert "**" not in out and "`" not in out
    assert "https://" not in out and "the referenced website" in out
    assert "Third one too" in out  # not truncated when caps are off


def test_empty_and_jsonish():
    assert sanitize_for_speech("") == ""
    assert sanitize_for_speech('{"a": 1, "b": 2}') == "I have the result ready."
