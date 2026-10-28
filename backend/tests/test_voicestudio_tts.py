"""V3.5 — unit tests for the VoiceStudio TTS provider.

Pure/mocked: no real VoiceStudio server, no network. An httpx.MockTransport drives
every success and failure path so error mapping, readiness gating, bounded sizes and
the request shape are all locked without the ~10 GB install.
"""
import asyncio
from urllib.parse import parse_qs

import httpx
import pytest

from backend.voice.implementations.voicestudio_tts import VoiceStudioTTS

WAV = b"RIFF" + b"\x00" * 64  # minimal RIFF/WAV-looking body


def _tts(handler, **kw) -> VoiceStudioTTS:
    return VoiceStudioTTS(base_url="http://127.0.0.1:3900", transport=httpx.MockTransport(handler), **kw)


def _form(request: httpx.Request) -> dict:
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}


# ── success ──────────────────────────────────────────────────────────────────

def test_successful_synthesis_returns_wav():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/generate"
        seen.update(_form(request))
        return httpx.Response(200, content=WAV, headers={"content-type": "audio/wav"})

    audio = _tts(handler, engine="omnivoice", voice="narrator")._synthesize_sync("Hello from SILVIA")
    assert audio == WAV
    assert seen["text"] == "Hello from SILVIA"
    assert seen["engine"] == "omnivoice"
    assert seen["preset_voice"] == "narrator"
    assert seen["stream"] == "false"


def test_profile_id_selects_saved_voice():
    def handler(request: httpx.Request) -> httpx.Response:
        form = _form(request)
        assert form["profile_id"] == "demo0001"
        assert "preset_voice" not in form  # profile takes precedence over preset
        return httpx.Response(200, content=WAV, headers={"content-type": "audio/wav"})

    assert _tts(handler, profile="demo0001", voice="ignored")._synthesize_sync("hi") == WAV


def test_defaults_omit_engine_and_voice():
    def handler(request: httpx.Request) -> httpx.Response:
        form = _form(request)
        assert "engine" not in form and "preset_voice" not in form
        return httpx.Response(200, content=WAV, headers={"content-type": "audio/wav"})

    assert _tts(handler)._synthesize_sync("hi") == WAV


def test_async_synthesize_path():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=WAV, headers={"content-type": "audio/wav"})

    assert asyncio.run(_tts(handler).synthesize("hi")) == WAV


# ── invalid input ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_empty_text_rejected(text):
    def handler(request):  # must never be called
        raise AssertionError("should not POST for empty text")

    with pytest.raises(RuntimeError, match="No text"):
        _tts(handler)._synthesize_sync(text)


# ── backend failures map to clear errors, no retries, no fallback ────────────

def test_offline_is_clear_error():
    def handler(request):
        raise httpx.ConnectError("connection refused")

    with pytest.raises(RuntimeError, match="not reachable"):
        _tts(handler)._synthesize_sync("hi")


def test_timeout_is_clear_error():
    def handler(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(RuntimeError, match="timed out"):
        _tts(handler)._synthesize_sync("hi")


def test_503_reports_starting_up():
    def handler(request):
        return httpx.Response(503, text="loading model")

    with pytest.raises(RuntimeError, match="still starting"):
        _tts(handler)._synthesize_sync("hi")


def test_422_reports_voice_engine():
    def handler(request):
        return httpx.Response(422, text="unknown preset_voice")

    with pytest.raises(RuntimeError, match="valid voice/engine"):
        _tts(handler)._synthesize_sync("hi")


def test_generic_error_status():
    def handler(request):
        return httpx.Response(500, text="boom")

    with pytest.raises(RuntimeError, match="error 500"):
        _tts(handler)._synthesize_sync("hi")


# ── invalid / unusable audio ─────────────────────────────────────────────────

def test_empty_audio_body_rejected():
    def handler(request):
        return httpx.Response(200, content=b"", headers={"content-type": "audio/wav"})

    with pytest.raises(RuntimeError, match="no audio"):
        _tts(handler)._synthesize_sync("hi")


def test_non_wav_body_rejected():
    def handler(request):
        return httpx.Response(200, content=b"OggS....", headers={"content-type": "audio/ogg"})

    with pytest.raises(RuntimeError, match="non-WAV"):
        _tts(handler)._synthesize_sync("hi")


def test_oversize_audio_rejected():
    big = b"RIFF" + b"\x00" * 2048

    def handler(request):
        return httpx.Response(200, content=big, headers={"content-type": "audio/wav"})

    with pytest.raises(RuntimeError, match="too large"):
        _tts(handler, max_bytes=512)._synthesize_sync("hi")


# ── health / readiness ───────────────────────────────────────────────────────

def test_health_ok():
    def handler(request):
        assert request.url.path == "/health"
        return httpx.Response(200, json={"status": "ok"})

    ready, msg = _tts(handler).health()
    assert ready and "ready" in msg


def test_health_starting_up_503():
    def handler(request):
        return httpx.Response(503, text="starting")

    ready, msg = _tts(handler).health()
    assert not ready and "starting up" in msg


def test_health_unreachable():
    def handler(request):
        raise httpx.ConnectError("refused")

    ready, msg = _tts(handler).health()
    assert not ready and "not reachable" in msg


# ── startup-race latch fix (VoiceService._recheck_tts) ────────────────────────

def _bare_service(tts_provider):
    """A VoiceService with a stale tts_available=False latch and the given provider."""
    from backend.app.services.voice_service import VoiceService
    from backend.app.models.voice import VoiceStatus

    svc = VoiceService.__new__(VoiceService)  # skip heavy __init__
    svc._status = VoiceStatus(
        available=False, stt_available=False, tts_available=False,
        listening=False, speaking=False, stt_provider="x",
        tts_provider="VoiceStudio", notes=["TTS: VoiceStudio unavailable"], speech_enabled=False,
    )

    class _Pipe:
        pass
    pipe = _Pipe()
    pipe.tts_provider = tts_provider
    svc._pipeline = pipe
    return svc


def test_recheck_unlatches_when_provider_became_ready():
    class Ready:
        def health(self):
            return True, "VoiceStudio ready"
    svc = _bare_service(Ready())
    ok, _note = svc._recheck_tts()
    assert ok is True
    assert svc._status.tts_available is True  # stale startup latch cleared


def test_recheck_stays_unavailable_with_specific_reason_when_not_ready():
    class Down:
        def health(self):
            return False, "VoiceStudio is starting up (model loading)"
    svc = _bare_service(Down())
    ok, note = svc._recheck_tts()
    assert ok is False
    assert svc._status.tts_available is False
    assert "starting up" in note  # specific reason, not a generic latch
