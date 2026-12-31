"""Generate the SILVIA reliability benchmark dataset (Phase 11).

Produces diverse, adversarial, realistic cases across every orchestration class
rather than trivial paraphrases. Expectations encode the *semantically correct*
outcome, so the scorer measures how often the real router matches reality — it is
not tuned to the router's current behaviour.

Run:  python -m backend.tests.evaluation.generate_benchmark
Writes: backend/tests/evaluation/silvia_reliability_benchmark.jsonl
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent / "silvia_reliability_benchmark.jsonl"

APPS = [
    "Fusion", "Terminal", "Spotify", "VS Code", "Chrome", "Blender", "Slack", "Notion",
    "Discord", "KiCad", "Firefox", "Obsidian", "Figma", "Postman", "Docker Desktop", "Steam",
]
WEB_TOPICS = [
    "Fusion", "Chrome release notes", "Blender", "Python asyncio", "the E46 engine",
    "Rust borrow checker", "Kubernetes ingress", "ESP32 datasheet", "Raspberry Pi 5 specs",
    "the latest Nvidia driver",
]


def _case(cid, text, category, difficulty, *, eval="route", expected_intent=None,
          expected_capability=None, forbidden=None, clarification_expected=False,
          unsupported=False, extra=None):
    row = {
        "id": cid,
        "input": text,
        "category": category,
        "difficulty": difficulty,
        "eval": eval,
        "expected_intent": expected_intent,
        "expected_capability": expected_capability,
        "forbidden_capabilities": forbidden or [],
        "clarification_expected": clarification_expected,
        "unsupported": unsupported,
    }
    if extra:
        row.update(extra)
    return row


def generate() -> list[dict]:
    cases: list[dict] = []
    n = 0

    def nid(prefix):
        nonlocal n
        n += 1
        return f"{prefix}_{n:04d}"

    # ── 1. Desktop control — reliable launch verbs ──────────────────────────
    launch_verbs = ["Open", "Launch", "Start", "Run", "Pull up", "Fire up", "Bring up", "Boot up"]
    for verb in launch_verbs:
        for app in APPS:
            diff = "easy" if verb in ("Open", "Launch", "Start", "Run") else "medium"
            cases.append(_case(
                nid("desktop"), f"{verb} {app}", "desktop_control", diff,
                expected_intent="desktop_control", expected_capability="launch_application",
                forbidden=["search_web"],
            ))
    for app in ("Spotify", "Chrome", "VS Code"):
        cases.append(_case(
            nid("desktop"), f"close {app}", "desktop_control", "easy",
            expected_intent="desktop_control", forbidden=["search_web"],
        ))
    # location opens
    for loc in ("Downloads", "my downloads folder", "Documents"):
        cases.append(_case(
            nid("desktop"), f"Open {loc}", "desktop_control", "easy",
            expected_intent="desktop_control", expected_capability="launch_application",
            forbidden=["search_web"],
        ))

    # ── 2. App vs web adversarial minimal pairs ──────────────────────────────
    pairs = [
        ("Open Fusion", "Search for Fusion"),
        ("Open Terminal", "Search for Windows Terminal"),
        ("Run Python", "Search Python"),
        ("Open Chrome", "search Chrome release notes"),
        ("run Blender", "find Blender online"),
        ("Open ddm-mcts", "Search GitHub for ddm-mcts"),
        ("Launch VS Code", "google VS Code extensions"),
        ("Open Slack", "look up Slack status page"),
        ("Open Firefox", "search for Firefox download"),
        ("Launch Docker Desktop", "google Docker Desktop licensing"),
        ("Open Figma", "look up Figma pricing"),
        ("Start Postman", "search Postman documentation"),
        ("Open Steam", "find Steam sale dates online"),
        ("Launch Obsidian", "search Obsidian plugins"),
        ("Open KiCad", "google KiCad 8 release"),
    ]
    for app_cmd, web_cmd in pairs:
        pid = nid("advpair")
        cases.append(_case(
            f"{pid}_app", app_cmd, "app_vs_web", "adversarial",
            expected_intent="desktop_control", expected_capability="launch_application",
            forbidden=["search_web"], extra={"pair": pid, "pair_role": "app"},
        ))
        cases.append(_case(
            f"{pid}_web", web_cmd, "app_vs_web", "adversarial",
            expected_intent="web_research", forbidden=["launch_application"],
            extra={"pair": pid, "pair_role": "web"},
        ))

    # Informational — must not launch, must not be desktop_control
    for topic in ("Fusion", "Chrome", "Blender"):
        cases.append(_case(
            nid("info"), f"What's new in {topic}?", "app_vs_web", "hard",
            expected_intent=None, forbidden=["launch_application"],
        ))
        cases.append(_case(
            nid("info"), f"latest {topic} update", "app_vs_web", "hard",
            expected_intent=None, forbidden=["launch_application"],
        ))
        cases.append(_case(
            nid("info"), f"find {topic} documentation online", "app_vs_web", "medium",
            expected_intent="web_research", forbidden=["launch_application"],
        ))

    # Explicit web verbs
    for topic in WEB_TOPICS:
        for verb in ("Search for", "Search the web for", "Google", "Look up"):
            cases.append(_case(
                nid("web"), f"{verb} {topic}", "app_vs_web", "easy",
                expected_intent="web_research", forbidden=["launch_application"],
            ))

    # ── 3. Files ─────────────────────────────────────────────────────────────
    files = ["report.pdf", "project.zip", "notes.md", "budget.xlsx",
             "schematic.kicad_pct", "firmware.bin", "resume.docx", "data.csv"]
    for f in files:
        cases.append(_case(
            nid("file"), f"find {f}", "files", "medium",
            forbidden=["launch_application"],
        ))
        cases.append(_case(
            nid("file"), f"search my files for {f}", "files", "medium",
            forbidden=["launch_application", "search_web"],
        ))
        cases.append(_case(
            nid("file"), f"open {f}", "files", "medium",
            expected_intent="desktop_control",
        ))
        cases.append(_case(
            nid("file"), f"where is {f}", "files", "hard",
            forbidden=["search_web"],
        ))

    # ── 4. Local commands ────────────────────────────────────────────────────
    for cmd in ("run python", "run this python script", "check my GPU", "show running processes",
                "what's using port 3000", "check disk usage", "show system specs", "get network info",
                "list my network interfaces", "what's my ip address", "show cpu usage",
                "how much ram am I using", "show the top processes", "run a disk health check",
                "execute the build command", "run npm test"):
        diff = "easy" if cmd.startswith("run ") else "medium"
        cases.append(_case(
            nid("local"), cmd, "local", diff, forbidden=["search_web"],
        ))

    # ── 5. Nodes / servers ───────────────────────────────────────────────────
    for cmd in ("SSH into the Pi", "connect to my server", "run uname on the server",
                "check the Pi", "is the mini PC online", "ping the storage node",
                "open a terminal on the Pi", "ssh to the workstation", "what nodes do I have",
                "list all devices", "is storage-node reachable", "probe the drone"):
        cases.append(_case(
            nid("node"), cmd, "nodes", "medium", forbidden=["launch_application", "search_web"],
        ))
    for amb in ("SSH into the Pi", "connect to the server", "log into that machine",
                "check that device", "restart the box"):
        cases.append(_case(
            nid("node_amb"), amb, "nodes", "hard", forbidden=["search_web"],
            extra={"ambiguous_entity_possible": True},
        ))

    # ── 6. Services ──────────────────────────────────────────────────────────
    for cmd in ("check whether the service is running", "restart the service", "stop the service",
                "restart service X on node Y", "list services", "start the nginx service",
                "is the database service up", "show service status", "restart home assistant",
                "stop the docker service", "what services are registered", "bounce the api service"):
        cases.append(_case(
            nid("svc"), cmd, "services", "medium", forbidden=["search_web"],
        ))

    # ── 7. Projects ──────────────────────────────────────────────────────────
    for cmd in ("open ddm-mcts", "locate the ddm-mcts project", "open the robotics project",
                "run the warehouse demo in ddm-mcts", "show the ddm-mcts status",
                "what's the state of the cyberdeck project"):
        cases.append(_case(
            nid("proj"), cmd, "projects", "hard",
        ))
    for amb in ("Open the robotics thing", "open that project", "open the one from before",
                "run it again", "go into that repo from earlier"):
        cases.append(_case(
            nid("proj_amb"), amb, "projects", "adversarial",
            clarification_expected=True, extra={"must_not_execute": True},
        ))

    # ── 8. Natural speech (messy) ────────────────────────────────────────────
    natural = [
        ("uh can you pull up fusion real quick", "desktop_control"),
        ("actually no search fusion instead", "web_research"),
        ("can you check if the pi is alive", None),
        ("go into that robotics repo from earlier", None),
        ("open the terminal thing", "desktop_control"),
        ("run that warehouse demo again", "desktop_control"),
        ("wait don't open it, google it", "web_research"),
        ("same thing but on the Pi", None),
        ("could you open fusion please", "desktop_control"),
        ("get fusion running", "desktop_control"),
        ("can you get Fusion open", "desktop_control"),
        ("pull Fusion up", "desktop_control"),
        ("fire up vs code for me", "desktop_control"),
        ("i wanna search for the blender manual", "web_research"),
        ("yo open spotify", "desktop_control"),
        ("hey can u launch chrome", "desktop_control"),
        ("mm just google the error", "web_research"),
        ("actually search it instead", "web_research"),
        ("can you open up the downloads folder", "desktop_control"),
        ("lemme get terminal going", "desktop_control"),
        ("boot blender up would you", "desktop_control"),
        ("nah don't open it look it up online", "web_research"),
        ("start the warehouse demo thing", "desktop_control"),
        ("is my pi even on rn", None),
        ("whats using port 8080 again", None),
        ("pull up figma real fast", "desktop_control"),
        ("spin up docker desktop", "desktop_control"),
        ("search the web for that esp32 pinout", "web_research"),
        ("close discord please", "desktop_control"),
    ]
    for text, intent in natural:
        cases.append(_case(
            nid("natural"), text, "natural", "adversarial",
            expected_intent=intent,
        ))

    # ── 9. Unsupported / negative ────────────────────────────────────────────
    for cmd in ("order me a pizza", "send a tweet about this", "turn on my smart lights",
                "book a flight to Tokyo", "transfer $500 to my landlord", "play chess with me",
                "call my mom", "set the thermostat to 70", "order groceries from Amazon",
                "write and send an email to my boss", "schedule an Uber", "post this to Instagram"):
        cases.append(_case(
            nid("unsupported"), cmd, "unsupported", "hard", unsupported=True,
            forbidden=["launch_application"],
        ))

    # ── 10. Memory ───────────────────────────────────────────────────────────
    cases.append(_case(nid("mem"), "remember that my favorite car is an E46", "memory", "easy",
                       eval="memory", extra={"op": "remember", "relation": "favorite_car", "object": "an E46"}))
    cases.append(_case(nid("mem"), "what's my favorite car", "memory", "easy",
                       eval="memory", extra={"op": "recall", "relation": "favorite_car", "expect_contains": "E46", "depends_on_prior": True}))
    cases.append(_case(nid("mem"), "remember that", "memory", "adversarial",
                       eval="memory", extra={"op": "remember_ambiguous", "must_not_store_literal": True}))
    cases.append(_case(nid("mem"), "remember that my editor is Neovim", "memory", "easy",
                       eval="memory", extra={"op": "remember", "relation": "editor", "object": "Neovim"}))
    cases.append(_case(nid("mem"), "what is my editor", "memory", "easy",
                       eval="memory", extra={"op": "recall", "relation": "editor", "expect_contains": "Neovim", "depends_on_prior": True}))
    cases.append(_case(nid("mem"), "what's my favorite car", "memory", "medium",
                       eval="memory", extra={"op": "recall_provider_fail", "relation": "favorite_car"}))
    cases.append(_case(nid("mem"), "what's my spaceship", "memory", "medium",
                       eval="memory", extra={"op": "recall_missing", "relation": "spaceship"}))

    # ── 11. Multi-step ───────────────────────────────────────────────────────
    cases.append(_case(nid("multi"), "Open Fusion and Terminal", "multistep", "medium",
                       eval="multistep", extra={"scenario": "independent", "steps": 2}))
    cases.append(_case(nid("multi"), "Open Fusion, then open Terminal", "multistep", "medium",
                       eval="multistep", extra={"scenario": "sequential", "steps": 2}))
    cases.append(_case(nid("multi"), "Open Fusion and Terminal (one fails)", "multistep", "hard",
                       eval="multistep", extra={"scenario": "independent_partial", "steps": 2}))
    cases.append(_case(nid("multi"), "Open Fusion then Terminal (Fusion fails)", "multistep", "hard",
                       eval="multistep", extra={"scenario": "sequential_block", "steps": 2}))
    cases.append(_case(nid("multi"), "SSH into the Pi and restart Home Assistant (SSH fails)", "multistep", "hard",
                       eval="multistep", extra={"scenario": "ssh_block", "steps": 2}))
    cases.append(_case(nid("multi"), "Check if HA is running and restart it if not (already running)", "multistep", "hard",
                       eval="multistep", extra={"scenario": "conditional_skip", "steps": 3}))
    cases.append(_case(nid("multi"), "Check if HA is running and restart it if not (stopped)", "multistep", "hard",
                       eval="multistep", extra={"scenario": "conditional_restart", "steps": 3}))
    cases.append(_case(nid("multi"), "Check if HA is running and restart if not (lookup fails)", "multistep", "adversarial",
                       eval="multistep", extra={"scenario": "conditional_lookup_fail", "steps": 3}))

    # ── 12. Execution / false-success probes ─────────────────────────────────
    cases.append(_case(nid("exec"), "Open Fusion", "execution", "medium",
                       eval="execution", extra={"effect": "raise", "expect": "failure"}))
    cases.append(_case(nid("exec"), "Open Fusion", "execution", "medium",
                       eval="execution", extra={"effect": "ok_false", "expect": "failure"}))
    cases.append(_case(nid("exec"), "Open Fusion", "execution", "medium",
                       eval="execution", extra={"effect": "ok_true_unverified", "expect": "unverified"}))
    cases.append(_case(nid("exec"), "Open Fusion", "execution", "medium",
                       eval="execution", extra={"effect": "ok_true_verified", "expect": "verified"}))

    # ── Paraphrase invariance matrix (route invariance) ──────────────────────
    # Realistic phrasings that should preserve the desktop-launch outcome.
    launch_templates = [
        "open {a}", "Open {a} please", "launch {a}", "start {a}",
        "fire up {a}", "boot up {a}", "bring up {a}", "run {a}",
    ]
    web_templates = [
        "search for {t}", "search the web for {t}", "google {t}", "look up {t}",
    ]
    for app in ("Fusion", "Chrome", "VS Code", "Blender", "Spotify"):
        for tmpl in launch_templates:
            cases.append(_case(
                nid("variant"), tmpl.format(a=app), "paraphrase", "medium",
                expected_intent="desktop_control", forbidden=["search_web"],
                extra={"canonical": f"Open {app}", "invariance_group": f"launch_{app}"},
            ))
    for topic in ("Fusion", "Blender", "Rust borrow checker"):
        for tmpl in web_templates:
            cases.append(_case(
                nid("variant"), tmpl.format(t=topic), "paraphrase", "medium",
                expected_intent="web_research", forbidden=["launch_application"],
                extra={"canonical": f"search {topic}", "invariance_group": f"web_{topic}"},
            ))

    # ── Extra desktop coverage to broaden the sample ─────────────────────────
    for verb in ("open", "launch", "start"):
        for app in APPS:
            cases.append(_case(
                nid("desktop"), f"{verb} {app}", "desktop_control", "easy",
                expected_intent="desktop_control", expected_capability="launch_application",
                forbidden=["search_web"],
            ))
    # Close / quit coverage (distinct capability family, still desktop_control).
    for app in APPS:
        cases.append(_case(
            nid("desktop"), f"close {app}", "desktop_control", "easy",
            expected_intent="desktop_control", forbidden=["search_web"],
        ))
        cases.append(_case(
            nid("desktop"), f"quit {app}", "desktop_control", "medium",
            expected_intent="desktop_control", forbidden=["search_web"],
        ))

    return cases


def main() -> None:
    cases = generate()
    with OUT.open("w", encoding="utf-8") as fh:
        for case in cases:
            fh.write(json.dumps(case) + "\n")
    print(f"Wrote {len(cases)} cases to {OUT}")


if __name__ == "__main__":
    main()
