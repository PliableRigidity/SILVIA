"""Persistent sessions: every conversation is saved locally as it happens.

- ``store``: the SQLite file (<runtime dir>/sessions.db): metadata, entries,
  schema versioning, ownership and crash recovery.
- ``recorder``: writes a live conversation into the store, incrementally.
- ``history``: rebuilds the model's context from stored entries.
- ``restore``: opens a stored session again (nothing is re-run).
- ``export``: Markdown and JSON.
- ``redact``: keeps recognisable secrets and bulky tool output out of storage.

Nothing here depends on an inference backend or an interface.
"""
from .store import (SessionError, SessionInUse, SessionInfo, SessionNotFound, SessionStore,
                    age, get_session_store)
from .recorder import SessionRecorder
from .restore import Restored, load

__all__ = ["SessionError", "SessionInUse", "SessionInfo", "SessionNotFound", "SessionStore",
           "SessionRecorder", "Restored", "load", "age", "get_session_store"]
