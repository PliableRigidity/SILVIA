"""V3.7 — routing regression: casual greetings must NOT enter the memory subsystem,
while explicit memory intent still routes to the memory tools.

Root cause fixed: planner._MEM_SHOW_RE made both the memory TYPE and the "memory" keyword
optional, so "what up" / "show X" / "get X" matched as "show memory for project X" and
produced "No memories found…". The fix requires a type OR an explicit memory keyword.
A companion apostrophe fix in conversation_state._SOCIAL_FULL lets straight-quote "what's
up" be recognised as social.
"""
from backend.app.tools.planner import _regex_memory
from backend.app.services.conversation_state import route_social, detect_opener


GREETINGS = ["what up", "what's up", "hey", "hello choom", "how are you",
             "yo", "sup", "hiya", "how's it going"]

# Explicit memory intents and the tool each should route to.
MEMORY_COMMANDS = {
    "record lesson: cache the model": "record_project_memory",
    "record decision: use qwen for chat": "record_project_memory",
    "remember this decision: we use VoiceStudio for TTS": "record_project_memory",
    "show decisions for cyberdeck": "get_project_memory",
    "show project memory dronehive": "get_project_memory",
    "what are the lessons for koi": "get_project_memory",
    "show all milestones": "get_project_memory",
    "why did we switch to qwen": "search_project_memory",
}


def test_greetings_do_not_route_to_memory():
    for g in GREETINGS:
        assert _regex_memory(g) is None, f"greeting {g!r} should NOT hit the memory planner"


def test_explicit_memory_commands_still_route_to_memory():
    for cmd, tool in MEMORY_COMMANDS.items():
        route = _regex_memory(cmd)
        assert route is not None, f"{cmd!r} should route to memory"
        assert route["name"] == tool, f"{cmd!r} -> {route['name']} (expected {tool})"


def test_bare_show_or_what_plus_word_is_not_memory():
    # The exact over-match class the bug came from: verb + bare token, no memory context.
    for q in ["what up", "show cyberdeck", "get coffee", "list stuff", "what now"]:
        assert _regex_memory(q) is None, f"{q!r} must not be read as a memory-project query"


def test_greetings_route_to_social_conversation():
    # With the persona active we skip the hardcoded quick replies; greetings must still be
    # recognised as social so they reach the conversational (persona) path.
    for g in ["what up", "what's up", "hey", "hello choom", "how are you"]:
        quick, goal = route_social(g, allow_quick=False)
        assert quick is None
        assert goal == "social", f"{g!r} should be social (got {goal!r})"


def test_quick_replies_still_available_without_persona():
    # Default behaviour (no persona) keeps the instant canned replies.
    quick, goal = route_social("how are you", allow_quick=True)
    assert quick is not None and goal is None


def test_straight_and_curly_apostrophe_whatsup_both_social():
    assert detect_opener("what's up") == "social"   # straight '
    assert detect_opener("what’s up") == "social"   # curly ’
