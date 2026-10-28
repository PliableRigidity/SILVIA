"""V3 Capri persona — unit tests for the optional personality overlay.

These are pure-function tests: no Ollama, no network, no second LLM. They lock the
guarantees that matter for V3:
  - Backward compatibility: no persona metadata ⇒ no overlay, SILVIA unchanged.
  - Mode behaviour: Balanced / Chaotic / Professional.
  - Professional suppresses humour-encouraging instructions.
  - Chaotic keeps tool/safety/permission language intact.
  - Correctness-first ground rules are always present.
  - Malformed / out-of-range settings degrade safely.
"""
import pytest

from backend.app.services import persona
from backend.app.services.persona import (
    CapriSettings,
    build_system_prompt,
    capri_overlay_for,
    parse_capri_settings,
    set_capri_persona,
    active_capri,
    capri_conv_base,
    capri_conv_examples,
    CAPRI_CONV_BASE,
    _CONV_BASE,
    _CONV_EXAMPLES,
)


@pytest.fixture(autouse=True)
def _reset_capri_ctx():
    """Ensure the per-request Capri ContextVar never leaks between tests."""
    set_capri_persona(None)
    yield
    set_capri_persona(None)


# --------------------------------------------------------------------------- #
# Backward compatibility — the most important guarantee
# --------------------------------------------------------------------------- #

def test_no_metadata_means_no_persona():
    assert parse_capri_settings(None) is None
    assert parse_capri_settings({}) is None
    assert parse_capri_settings({"persona": "silvia"}) is None
    assert parse_capri_settings({"persona": "other"}) is None
    assert parse_capri_settings("not-a-dict") is None


def test_overlay_empty_without_persona():
    assert capri_overlay_for(None) == ""
    assert capri_overlay_for(CapriSettings(enabled=False)) == ""


def test_build_system_prompt_unchanged_without_capri():
    set_capri_persona(None)
    prompt = build_system_prompt("explain the difference between EKF and UKF")
    assert "CAPRI PERSONA" not in prompt
    # Core identity + truth protocol remain intact.
    assert "You are SILVIA" in prompt
    assert "TRUTH PROTOCOL" in prompt


def test_build_system_prompt_adds_capri_when_active():
    set_capri_persona({"persona": "capri"})
    prompt = build_system_prompt("explain the difference between EKF and UKF")
    assert "CAPRI PERSONA" in prompt
    # Safety/truth core is still present and comes before the persona overlay.
    assert "TRUTH PROTOCOL" in prompt
    assert prompt.index("TRUTH PROTOCOL") < prompt.index("CAPRI PERSONA")


def test_capri_conv_base_swaps_identity_but_keeps_safety():
    # No persona → the plain SILVIA base is used unchanged.
    set_capri_persona(None)
    assert capri_conv_base(_CONV_BASE) == _CONV_BASE
    # Balanced persona → Capri identity base, but the TRUTH/grounding rules are preserved.
    set_capri_persona({"persona": "capri", "persona_mode": "balanced"})
    base = capri_conv_base(_CONV_BASE)
    assert base == CAPRI_CONV_BASE
    assert "You are Capri" in base
    assert "TRUTH RULE" in base          # safety/anti-hallucination carried over verbatim
    assert "Never invent system status" in base
    # Professional mode keeps the concise default base (modes stay distinct).
    set_capri_persona({"persona": "capri", "persona_mode": "professional"})
    assert capri_conv_base(_CONV_BASE) == _CONV_BASE
    set_capri_persona(None)


def test_capri_conv_examples_replace_generic_social_fewshots():
    set_capri_persona(None)
    assert capri_conv_examples("social", _CONV_EXAMPLES["social"]) == _CONV_EXAMPLES["social"]
    # The generic social few-shots literally teach "Doing alright."; Capri's must not.
    generic = " ".join(m["content"] for m in _CONV_EXAMPLES["social"])
    assert "Doing alright" in generic
    set_capri_persona({"persona": "capri", "persona_mode": "balanced"})
    capri = capri_conv_examples("social", _CONV_EXAMPLES["social"])
    assert capri != _CONV_EXAMPLES["social"]
    joined = " ".join(m["content"] for m in capri)
    assert "Doing alright" not in joined
    # Professional falls back to the default few-shots.
    set_capri_persona({"persona": "capri", "persona_mode": "professional"})
    assert capri_conv_examples("social", _CONV_EXAMPLES["social"]) == _CONV_EXAMPLES["social"]
    set_capri_persona(None)


def test_persona_instructions_reach_the_final_prompt_for_a_greeting():
    """Proof the persona actually lands in the prompt a greeting would be answered with
    (not merely that the module exists): the exact hook the conversation path runs
    (set_capri_persona from metadata) + the exact assembly (build_system_prompt)."""
    set_capri_persona({"persona": "capri", "persona_mode": "balanced"})
    prompt = build_system_prompt("hello choom")
    # The character, the ground rules, and the new short/greeting directive are all present.
    assert "You are CAPRI" in prompt
    assert "Correctness first, character second" in prompt
    assert "SHORT & SOCIAL TURNS" in prompt
    # It explicitly forbids the exact generic opener the user saw.
    assert "How can I help you today?" in prompt  # (named as a thing NOT to say)
    assert "IN CHARACTER" in prompt


def test_greeting_directive_scopes_to_balanced_and_chaotic_only():
    for mode in ("balanced", "chaotic"):
        set_capri_persona({"persona": "capri", "persona_mode": mode})
        assert "SHORT & SOCIAL TURNS" in build_system_prompt("hey")
    set_capri_persona({"persona": "capri", "persona_mode": "professional"})
    pro = build_system_prompt("hey")
    assert "CAPRI PERSONA" in pro
    assert "SHORT & SOCIAL TURNS" not in pro  # professional stays plain


# --------------------------------------------------------------------------- #
# Defaults and parsing
# --------------------------------------------------------------------------- #

def test_default_balanced_settings():
    s = parse_capri_settings({"persona": "capri"})
    assert s is not None
    assert s.enabled is True
    assert s.mode == "balanced"
    assert (s.humour, s.sarcasm, s.mischief) == (70, 65, 55)
    assert s.expressions is True


def test_persona_name_case_insensitive():
    assert parse_capri_settings({"persona": "CAPRI"}) is not None
    assert parse_capri_settings({"persona": " Capri "}) is not None


def test_mode_switching():
    for mode in ("balanced", "chaotic", "professional"):
        s = parse_capri_settings({"persona": "capri", "persona_mode": mode})
        assert s.mode == mode


def test_invalid_mode_falls_back_to_balanced():
    s = parse_capri_settings({"persona": "capri", "persona_mode": "gremlin"})
    assert s.mode == "balanced"
    s2 = parse_capri_settings({"persona": "capri", "persona_mode": 42})
    assert s2.mode == "balanced"


def test_intensity_clamped_and_coerced():
    s = parse_capri_settings(
        {"persona": "capri", "humour": 200, "sarcasm": -5, "mischief": "80"}
    )
    assert s.humour == 100
    assert s.sarcasm == 0
    assert s.mischief == 80


def test_malformed_intensity_uses_defaults():
    s = parse_capri_settings(
        {"persona": "capri", "humour": "lots", "sarcasm": None, "mischief": {}}
    )
    assert (s.humour, s.sarcasm, s.mischief) == (70, 65, 55)


def test_expressions_flag_parsing():
    assert parse_capri_settings({"persona": "capri"}).expressions is True
    assert parse_capri_settings({"persona": "capri", "expressions": False}).expressions is False
    assert parse_capri_settings({"persona": "capri", "expressions": "false"}).expressions is False
    assert parse_capri_settings({"persona": "capri", "expressions": 0}).expressions is False
    assert parse_capri_settings({"persona": "capri", "expressions": "on"}).expressions is True


# --------------------------------------------------------------------------- #
# Overlay content guarantees
# --------------------------------------------------------------------------- #

def _overlay(mode, **kw):
    return capri_overlay_for(parse_capri_settings({"persona": "capri", "persona_mode": mode, **kw}))


def test_overlay_starts_with_separator():
    assert _overlay("balanced").startswith("\n\n")


def test_ground_rules_always_present_in_every_mode():
    for mode in ("balanced", "chaotic", "professional"):
        o = _overlay(mode)
        assert "Correctness first" in o
        assert "Read the room" in o          # serious topics → drop humour
        assert "cannot see the user's screen" in o  # no fabricated observation
        assert "never the user" in o          # tease the situation, not insults


def test_balanced_has_dials_and_balanced_block():
    o = _overlay("balanced")
    assert "CAPRI MODE — BALANCED" in o
    assert "CAPRI DIALS" in o


def test_professional_suppresses_humour():
    o = _overlay("professional")
    assert "CAPRI MODE — PROFESSIONAL" in o
    assert "FRIDAY" in o
    # Professional must NOT carry the humour-encouraging dials or the playful blocks.
    assert "CAPRI DIALS" not in o
    assert "CAPRI MODE — BALANCED" not in o
    assert "CAPRI MODE — CHAOTIC" not in o
    # But the correctness/safety ground rules remain.
    assert "Correctness first" in o


def test_chaotic_preserves_tools_safety_permissions():
    o = _overlay("chaotic")
    assert "CAPRI MODE — CHAOTIC" in o
    assert "CAPRI DIALS" in o
    # The defining guarantee: chaotic changes tone ONLY.
    assert "permission" in o.lower()
    assert "safety" in o.lower()
    assert "same" in o.lower()


def test_intensity_levels_reflected_in_dials():
    high = _overlay("chaotic", humour=95, sarcasm=95, mischief=95)
    assert "at every good opening" in high
    low = _overlay("balanced", humour=10, sarcasm=10, mischief=10)
    assert "almost never" in low


# --------------------------------------------------------------------------- #
# ContextVar plumbing
# --------------------------------------------------------------------------- #

def test_set_and_active_capri():
    assert active_capri() is None
    set_capri_persona({"persona": "capri", "persona_mode": "chaotic"})
    a = active_capri()
    assert a is not None and a.mode == "chaotic"
    set_capri_persona(None)
    assert active_capri() is None


def test_set_capri_returns_settings():
    assert persona.set_capri_persona({"persona": "capri"}) is not None
    assert persona.set_capri_persona({"persona": "nope"}) is None
