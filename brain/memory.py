# brain/memory.py
# Conversation memory: keeps recent turns verbatim, persists to disk so Nova
# remembers across restarts, and rolls older turns into a running summary so
# the context window never overflows.

from __future__ import annotations

import json
import threading
from utils.state import atomic_json
from pathlib import Path
from typing import Callable, List, Dict, Optional


class ConversationMemory:
    def __init__(
        self,
        path: str,
        system_prompt: str,
        max_turns: int = 20,
        summarize_after: int = 30,
        summarize_fn: Optional[Callable[[List[Dict]], str]] = None,
    ):
        self.path = Path(path)
        self.system_prompt = system_prompt
        self.max_turns = max_turns
        self.summarize_after = summarize_after
        self.summarize_fn = summarize_fn

        self.summary: str = ""
        self._lock = threading.RLock()
        self.messages: List[Dict[str, str]] = []  # {"role": "user"|"assistant", "content": ...}
        self._load()

    # ---- persistence -------------------------------------------------------
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.summary = data.get("summary", "")
            self.messages = data.get("messages", [])
        except Exception as e:
            print(f"[memory] could not load {self.path}: {e}")

    def save(self) -> None:
        with self._lock:
            atomic_json(self.path, {"summary": self.summary, "messages": self.messages})

    # ---- mutation ----------------------------------------------------------
    def add_user(self, text: str):
        with self._lock:
            message = {"role": "user", "content": text}
            self.messages.append(message)
            self.save()
            return message

    def add_assistant(self, text: str, after=None) -> None:
        with self._lock:
            message = {"role": "assistant", "content": text}
            if after is None:
                self.messages.append(message)
            else:
                index = next((i for i, item in enumerate(self.messages) if item is after), None)
                if index is None:
                    return
                self.messages.insert(index + 1, message)
            self.save()

    def reset(self) -> None:
        with self._lock:
            self.summary = ""
            self.messages = []
            self.save()

    # ---- read for the LLM --------------------------------------------------
    def build_messages(self) -> List[Dict[str, str]]:
        """System prompt + rolling summary + recent turns, ready for the API."""
        msgs: List[Dict[str, str]] = [{"role": "system", "content": self.system_prompt}]
        if self.summary:
            msgs.append(
                {
                    "role": "system",
                    "content": f"Summary of earlier conversation:\n{self.summary}",
                }
            )
        with self._lock:
            msgs.extend(dict(item) for item in self.messages)
        return msgs

    # ---- compaction --------------------------------------------------------
    def maybe_summarize(self) -> None:
        """Once history grows past summarize_after, fold the oldest turns into
        the running summary and keep only the most recent max_turns verbatim."""
        if self.summarize_fn is None:
            return
        if len(self.messages) <= self.summarize_after:
            return

        with self._lock:
            cut = len(self.messages) - self.max_turns
            while cut > 0 and self.messages[cut]["role"] != "user":
                cut -= 1
            if not cut:
                return
            older = [dict(item) for item in self.messages[:cut]]
            original_summary = self.summary

        to_summarize: List[Dict[str, str]] = []
        if self.summary:
            to_summarize.append(
                {"role": "system", "content": f"Existing summary:\n{self.summary}"}
            )
        to_summarize.extend(older)

        try:
            summary = self.summarize_fn(to_summarize)
            with self._lock:
                if self.summary != original_summary or self.messages[:cut] != older:
                    return
                self.summary = summary
                self.messages = self.messages[cut:]
                self.save()
        except Exception as e:
            print(f"[memory] summarize failed, keeping full history: {e}")
