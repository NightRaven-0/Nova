"""Regression tests: no microphone, real messages, app launches, or power actions."""
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

import numpy as np
from nova.brain.memory import ConversationMemory
from nova.brain.gpt_llm import SpokenReply, resolve_model_name, SentenceStream
from nova.brain import model_policy
from nova.skills import messages, apps
from nova.tts.playback import AudioQueue, SpeechGate
from nova.utils.session import SessionJournal


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "memory.json"
        self.memory = ConversationMemory(self.path, "test", max_turns=2, summarize_after=4)

    def test_user_turn_is_durable_before_generation(self):
        self.memory.add_user("remember this")
        self.assertEqual(json.loads(self.path.read_text())["messages"][0]["content"], "remember this")

    def test_interruption_only_commits_completed_audio(self):
        memory = self.memory
        class Brain:
            _summarize_in_background = Mock()
            def ask_stream(self, text, playback=None):
                playback.turn = memory.add_user(text)
                yield "Actually spoken."
                yield "Only half spoken."
                yield "Queued and never spoken."
        brain = Brain()
        brain.memory = memory
        reply = SpokenReply(brain, "hello")
        list(reply)
        reply.sentence_started("Actually spoken.")
        reply.sentence_finished("Actually spoken.")
        reply.sentence_started("Only half spoken.")
        reply.finish_playback(interrupted=True)
        text = memory.messages[-1]["content"]
        self.assertIn("Actually spoken", text)
        self.assertIn("interrupted", text)
        self.assertNotIn("Only half", text)
        self.assertNotIn("Queued", text)

    def test_late_delivery_receipt_is_inserted_in_its_own_turn(self):
        turn = self.memory.add_user("first")
        self.memory.add_user("second")
        self.memory.add_assistant("first reply", after=turn)
        self.assertEqual([m["content"] for m in self.memory.messages], ["first", "first reply", "second"])

    def test_summarization_does_not_block_new_memory(self):
        for i in range(3):
            self.memory.add_user(str(i))
            self.memory.add_assistant("answer")
        entered, release = threading.Event(), threading.Event()
        def summarize(_):
            entered.set()
            release.wait(2)
            return "summary"
        self.memory.summarize_fn = summarize
        thread = threading.Thread(target=self.memory.maybe_summarize)
        thread.start()
        self.assertTrue(entered.wait(1))
        self.memory.add_user("new while summary runs")
        release.set()
        thread.join(2)
        self.assertEqual(self.memory.messages[-1]["content"], "new while summary runs")
        self.assertEqual(self.memory.summary, "summary")


class PlaybackTests(unittest.TestCase):
    def test_abort_discards_current_and_queued_audio(self):
        audio = AudioQueue()
        audio.put(("audio", np.ones(100, dtype=np.int16)))
        audio.put(("audio", np.full(100, 2, dtype=np.int16)))
        output = np.zeros((25, 1), dtype=np.int16)
        self.assertTrue(audio.fill(output))
        self.assertTrue(np.all(output == 1))
        audio.abort()
        self.assertFalse(audio.fill(output))
        self.assertFalse(output.any())
        self.assertTrue(audio.items.empty())

    def test_producer_cannot_requeue_after_abort(self):
        audio = AudioQueue()
        audio.abort()
        self.assertFalse(audio.put(("audio", np.ones(10))))

    def test_sentence_receipt_follows_all_samples(self):
        audio = AudioQueue()
        audio.put(("start", "sentence"))
        audio.put(("audio", np.ones(50, dtype=np.int16)))
        audio.put(("end", "sentence"))
        audio.put(("done", None))
        output = np.zeros((25, 1), dtype=np.int16)
        audio.fill(output)
        self.assertEqual(audio.events.get(), ("start", "sentence"))
        self.assertTrue(audio.events.empty())
        audio.fill(output)
        self.assertTrue(audio.events.empty())
        self.assertFalse(audio.fill(output))
        self.assertEqual(audio.events.get(), ("end", "sentence"))

    @patch("nova.tts.playback.BARGE_USE_VAD", False)
    def test_speech_gate_requires_sustained_speech(self):
        gate = SpeechGate(threshold=.01, duration_ms=96)
        speech = np.full(512, .03, np.float32)
        self.assertFalse(gate.feed(speech))
        self.assertFalse(gate.feed(speech))
        self.assertTrue(gate.feed(speech))
        self.assertFalse(gate.feed(np.zeros(512, np.float32)))

    def test_short_first_sentence_and_split_thinking_tags(self):
        stream = SentenceStream()
        self.assertEqual(stream.feed("<thi"), [])
        self.assertEqual(stream.feed("nk>secret</think>Hi there! Next"), ["Hi there!"])


class ModeTests(unittest.TestCase):
    def setUp(self):
        model_policy._previous = None
        self.active = "qwen3:14b"
        installed = {"qwen3:8b", "qwen3:14b", "qwen3:4b", "qwen3.5:2b"}
        self.patches = [
            patch("nova.brain.model_ladder.installed_tags", return_value=installed),
            patch("nova.brain.gpt_llm.get_active_model", side_effect=lambda: self.active),
            patch("nova.brain.gpt_llm.set_active_model", side_effect=lambda tag: setattr(self, "active", tag)),
            patch("nova.brain.gpt_llm.warm_up_model"), patch("nova.brain.model_ladder.unload"),
            patch("nova.brain.model_ladder.note_manual_switch"), patch("nova.brain.model_policy.threading.Thread"),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def test_gaming_uses_four_b_and_restores_exact_previous_model(self):
        model_policy.enter_gaming()
        self.assertEqual(self.active, "qwen3:4b")
        model_policy.enter_gaming()
        self.assertEqual(model_policy._previous, "qwen3:14b")
        model_policy.leave_gaming()
        self.assertEqual(self.active, "qwen3:14b")
        self.assertFalse(model_policy.gaming_active())

    def test_manual_switch_cancels_old_gaming_return(self):
        model_policy.enter_gaming()
        model_policy.switch("qwen3:8b")
        self.assertFalse(model_policy.gaming_active())
        model_policy.leave_gaming()
        self.assertEqual(self.active, "qwen3:8b")

    def test_game_closing_restores_model_automatically(self):
        model_policy.enter_gaming()
        with patch("nova.brain.model_policy.time.sleep"), patch("nova.brain.model_policy.game_running", side_effect=[True, False, False, False]):
            model_policy._watch_game(model_policy._generation)
        self.assertEqual(self.active, "qwen3:14b")

    def test_spoken_aliases(self):
        self.assertEqual(resolve_model_name("14b"), "qwen3:14b")
        self.assertEqual(resolve_model_name("fast"), "qwen3:8b")
        self.assertEqual(resolve_model_name("2b"), "qwen3.5:2b")


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "session.json"
        self.window = {"process": "brave.exe", "title": "Work", "hwnd": 1}
        self.handler = patch.object(SessionJournal, "_install_shutdown_handler")
        self.handler.start()
        self.addCleanup(self.handler.stop)

    def start(self):
        journal = SessionJournal(self.path, snapshot=lambda: [self.window])
        journal.start()
        self.addCleanup(lambda: journal.close())
        return journal

    def test_first_start_has_no_recovery_offer_and_clean_close_has_checkpoint(self):
        journal = self.start()
        self.assertEqual(journal.recovery_offer(), "")
        self.assertFalse(json.loads(self.path.read_text())["clean_exit"])
        journal.close()
        saved = json.loads(self.path.read_text())
        self.assertTrue(saved["clean_exit"])
        self.assertEqual(saved["windows"], [self.window])

    def test_dirty_exit_offers_recovery_without_launching(self):
        self.path.write_text(json.dumps({"clean_exit": False, "windows": [self.window, self.window]}))
        with patch("nova.skills.apps.open_application") as launch:
            journal = self.start()
            self.assertIn("resume", journal.recovery_offer())
            self.assertEqual(journal.recovery_apps(), ["brave"])
            launch.assert_not_called()
            journal.discard_recovery()
            self.assertIsNone(json.loads(self.path.read_text())["recovery"])

    def test_memory_flush_failure_keeps_dirty_marker(self):
        journal = self.start()
        journal._flush = Mock(side_effect=OSError("disk full"))
        journal.close()
        self.assertFalse(json.loads(self.path.read_text())["clean_exit"])

    def test_launch_batch_skips_running_apps(self):
        with patch("nova.skills.apps.is_running", side_effect=lambda app: app == "discord"), patch("nova.skills.apps.open_application", return_value="Opening brave.") as launch:
            apps.launch_apps(["brave", "discord", "brave"])
        launch.assert_called_once_with({"app": "brave"})


class MessageTests(unittest.TestCase):
    def setUp(self):
        messages._pending = None
        self.window = {"hwnd": 3, "pid": 5, "process": "Discord.exe", "title": "Alex - Discord"}

    def test_draft_never_types_or_sends_and_flattens_newlines(self):
        with patch("nova.skills.messages.window_info", return_value=self.window), patch("nova.skills.typing._send_text_windows") as type_text:
            reply = messages.draft_message({"text": "hello\nworld"})
            type_text.assert_not_called()
            self.assertIn("hello world", reply)

    def test_changed_conversation_cannot_receive_draft(self):
        with patch("nova.skills.messages.window_info", return_value=self.window):
            messages.draft_message({"text": "hello"})
        with patch("nova.skills.messages.window_info", return_value={**self.window, "title": "Someone else"}), patch("nova.skills.typing._send_text_windows") as type_text:
            self.assertIn("changed", messages.send_pending())
            type_text.assert_not_called()

    def test_send_requires_verified_empty_editor_and_matching_draft(self):
        with patch("nova.skills.messages.window_info", return_value=self.window):
            messages.draft_message({"text": "hello"})
            with patch("nova.skills.messages.focused_editor", side_effect=[{"id": "a", "value": ""}, {"id": "a", "value": "hello"}]), patch("nova.skills.typing._send_text_windows", return_value=5), patch("nova.skills.typing._press_enter_windows") as enter:
                self.assertIn("Send", messages.send_pending())
                enter.assert_called_once()
            self.assertIn("no current", messages.send_pending())

    def test_unverified_editor_does_not_type(self):
        with patch("nova.skills.messages.window_info", return_value=self.window):
            messages.draft_message({"text": "hello"})
            with patch("nova.skills.messages.focused_editor", return_value=None), patch("nova.skills.typing._send_text_windows") as type_text:
                messages.send_pending()
                type_text.assert_not_called()


if __name__ == "__main__":
    unittest.main()
