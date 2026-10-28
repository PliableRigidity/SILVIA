"""VoiceStudio TTS provider — local speech synthesis via the VoiceStudio HTTP API.

VoiceStudio (github.com/debpalash/VoiceStudio) is AGPL-3.0, so this integrates ONLY
by calling its local HTTP API — none of its source is copied or vendored.

Verified contract (from VoiceStudio source, 2026-10):
  - Synthesis:  POST {base}/generate   (form fields; `text` required, optional
                `engine`, `preset_voice`/`profile_id`, `stream`) → raw audio/wav bytes.
  - Readiness:  GET  {base}/health     → 200 {"status":"ok"} once ready, 503 while
                the server is still starting / loading a model.
  - Default local address: http://127.0.0.1:3900 (loopback-only by default).

Reliability rules honoured here (V3.5 brief):
  - Connection + model-readiness checks (`health()`), request timeout, bounded
    response size, clear error reporting, valid-audio-format handling.
  - No uncontrolled retries (a single attempt per request).
  - Failures are raised, never silently rerouted into another provider.
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from backend.voice.pipeline import TTSProvider

logger = logging.getLogger(__name__)

# Cap the audio we will buffer from a single synthesis (defensive bound).
_MAX_AUDIO_BYTES = 50 * 1024 * 1024


class VoiceStudioTTS(TTSProvider):
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:3900",
        engine: str = "",
        voice: str = "",
        profile: str = "",
        timeout: float = 120.0,
        max_bytes: int = _MAX_AUDIO_BYTES,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = (base_url or "http://127.0.0.1:3900").rstrip("/")
        self._engine = engine or ""
        self._voice = voice or ""          # preset_voice (engines that expose presets)
        self._profile = profile or ""      # profile_id (saved voices, e.g. the Demo Voice)
        self._timeout = timeout
        self._max_bytes = max_bytes
        self._transport = transport  # injectable for tests (httpx.MockTransport)

    @property
    def available(self) -> bool:
        # The provider itself is always importable/usable; actual reachability is a
        # separate, observable check (`health()`), so a down backend is reported as a
        # clear TTS-unavailable note rather than hidden here.
        return True

    @property
    def error(self) -> str | None:
        return None

    @property
    def base_url(self) -> str:
        return self._base_url

    def health(self) -> tuple[bool, str]:
        """Return (ready, message) for VoiceStudio. 503 means 'still starting'."""
        try:
            with httpx.Client(timeout=5.0, transport=self._transport) as client:
                r = client.get(self._base_url + "/health")
        except httpx.RequestError as e:
            return False, f"VoiceStudio not reachable at {self._base_url}: {e}"
        if r.status_code == 503:
            return False, "VoiceStudio is starting up (model loading)"
        if r.status_code != 200:
            return False, f"VoiceStudio health returned {r.status_code}"
        try:
            ok = str(r.json().get("status", "")).lower() == "ok"
        except Exception:
            ok = False
        return (True, f"VoiceStudio ready at {self._base_url}") if ok else (
            False,
            f"VoiceStudio reachable but not ready at {self._base_url}",
        )

    async def synthesize(self, text: str) -> bytes:
        return await asyncio.to_thread(self._synthesize_sync, text)

    def _synthesize_sync(self, text: str) -> bytes:
        if not text or not text.strip():
            raise RuntimeError("No text to synthesize")

        form: dict[str, str] = {"text": text, "stream": "false"}
        if self._engine:
            form["engine"] = self._engine
        if self._profile:
            form["profile_id"] = self._profile
        elif self._voice:
            form["preset_voice"] = self._voice

        logger.info(
            "VoiceStudio TTS: %d chars → %s/generate (engine=%s profile=%s voice=%s)",
            len(text), self._base_url, self._engine or "(default)",
            self._profile or "(none)", self._voice or "(default)",
        )

        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                r = client.post(self._base_url + "/generate", data=form)
        except httpx.TimeoutException as e:
            raise RuntimeError(
                f"VoiceStudio timed out after {self._timeout:.0f}s (cold start may be downloading a model)"
            ) from e
        except httpx.RequestError as e:
            raise RuntimeError(f"VoiceStudio not reachable at {self._base_url}: {e}") from e

        if r.status_code == 503:
            raise RuntimeError("VoiceStudio is still starting (model loading). Try again shortly.")
        if r.status_code == 422:
            raise RuntimeError(f"VoiceStudio needs a valid voice/engine (422): {r.text[:200]}")
        if r.status_code == 400:
            raise RuntimeError(f"VoiceStudio rejected the request (400): {r.text[:200]}")
        if r.status_code != 200:
            raise RuntimeError(f"VoiceStudio error {r.status_code}: {r.text[:200]}")

        audio = r.content or b""
        ctype = r.headers.get("content-type", "")
        if len(audio) == 0:
            raise RuntimeError("VoiceStudio returned no audio")
        if len(audio) > self._max_bytes:
            raise RuntimeError(f"VoiceStudio audio too large ({len(audio)} bytes)")
        # The /api/voice/synthesize contract and Capri's player require WAV. VoiceStudio
        # /generate returns audio/wav; guard so a non-WAV body is surfaced, not played.
        if not (ctype.startswith("audio/") or ctype == ""):
            raise RuntimeError(f"VoiceStudio returned unexpected content-type: {ctype!r}")
        if audio[:4] != b"RIFF":
            raise RuntimeError(
                f"VoiceStudio returned non-WAV audio (content-type={ctype!r}); expected a RIFF/WAV body"
            )

        logger.info("VoiceStudio TTS: %d bytes of WAV audio", len(audio))
        return audio
