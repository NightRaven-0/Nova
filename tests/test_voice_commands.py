"""Capture and routing regressions; no physical microphone or model changes."""
import unittest
import threading
from unittest.mock import patch

import numpy as np
from nova.brain.fastpath import route_command
from nova.brain.gpt_llm import resolve_model_name, _looks_like_conn_error, _ollama_failure, Brain
from nova.config import SMART_MODEL, HEAVY_MODEL, EVERYDAY_MODEL
from nova.utils.audio_utils import record_utterance


class VoiceModelTests(unittest.TestCase):
    def test_spoken_model_sizes_resolve(self):
        installed = {SMART_MODEL, HEAVY_MODEL, EVERYDAY_MODEL, "qwen3:4b", "qwen3.5:2b"}
        for phrase in ("14b", "14 b", "fourteen B", "fourteen bee", "fourteen billion parameters"):
            with self.subTest(phrase=phrase):
                self.assertEqual(resolve_model_name(phrase, installed), SMART_MODEL)
        self.assertEqual(resolve_model_name("thirty-five B", installed), HEAVY_MODEL)
        self.assertEqual(resolve_model_name("four B", installed), "qwen3:4b")
        self.assertEqual(resolve_model_name("eight B", installed), EVERYDAY_MODEL)
        self.assertEqual(resolve_model_name("two B", installed), "qwen3.5:2b")
        self.assertEqual(resolve_model_name("a bigger", installed), HEAVY_MODEL)

    def test_model_requests_execute_without_inference(self):
        for phrase in ("switch to 14b", "switch to fourteen B", "switch the model to fourteen B",
                       "use the 14 B model", "14B", "fourteen bee", "a bigger brain"):
            with self.subTest(phrase=phrase), patch("nova.brain.fastpath.dispatch", return_value="switched") as dispatch:
                self.assertEqual(route_command(phrase), ("switched", False))
                self.assertEqual(dispatch.call_args.args[0], "switch_model")
        with patch("nova.brain.fastpath.dispatch") as dispatch:
            self.assertIsNone(route_command("what is a fourteen billion parameter model"))
            dispatch.assert_not_called()

    def test_timeout_does_not_claim_ollama_is_offline(self):
        error = TimeoutError("Request timed out.")
        self.assertFalse(_looks_like_conn_error(error))
        message = _ollama_failure(error, HEAVY_MODEL)
        self.assertIn("took too long", message)
        self.assertNotIn("serve", message)
        self.assertNotIn("pulled", message)
        self.assertIn("connect", _ollama_failure(ConnectionError("connection refused"), HEAVY_MODEL))

    def test_local_client_allows_a_cold_model_load(self):
        with patch("nova.brain.gpt_llm.ConversationMemory"), patch("nova.brain.gpt_llm.OpenAI") as client:
            Brain()
        self.assertGreaterEqual(client.call_args.kwargs["timeout"].read, 120)

    def test_model_control_does_not_wait_for_a_stuck_generation(self):
        brain = Brain.__new__(Brain)
        brain._lock = threading.Lock()
        brain._cancel = threading.Event()
        brain._cancel.set()
        brain._lock.acquire()
        finished = threading.Event()
        replies = []
        def run():
            replies.extend(brain.ask_stream("switch to 14B"))
            finished.set()
        with patch("nova.brain.gpt_llm.route_command", return_value=("Switched.", False)):
            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            try:
                self.assertTrue(finished.wait(1), "local control waited for generation")
                self.assertTrue(brain._cancel.is_set())
                self.assertEqual(replies, ["Switched."])
            finally:
                brain._lock.release()
                worker.join(1)


class CaptureTests(unittest.TestCase):
    def capture(self, levels, **kwargs):
        frames = iter(np.full((480, 1), level, dtype=np.float32) for level in levels)
        with patch("nova.utils.audio_utils.sd.InputStream") as stream, \
             patch("nova.ui.state.stopping", return_value=False), \
             patch("nova.ui.state.set_phase"), patch("nova.utils.afk.note_voice_activity"):
            stream.return_value.__enter__.return_value.read.side_effect = lambda _: (next(frames), False)
            return record_utterance(silence_threshold=.01, **kwargs)

    def test_quiet_opening_is_kept_before_louder_syllable(self):
        audio = self.capture([.002, .003, .006, .03, 0, 0], silence_ms=60, preroll_ms=90)
        self.assertAlmostEqual(float(audio[0]), .003)
        self.assertEqual(audio.size, 5 * 480)

    def test_brief_pause_does_not_split_a_preset_command(self):
        audio = self.capture([.03] + [0] * 18 + [.04] + [0] * 27)
        self.assertIn(np.float32(.04), audio)

    def test_idle_timeout_and_interrupted_prefix_are_preserved(self):
        self.assertIsNone(self.capture([0, 0], start_timeout_s=.06))
        prefix = np.full(512, .05, np.float32)
        audio = self.capture([.03, 0, 0], initial_audio=prefix, silence_ms=60)
        np.testing.assert_array_equal(audio[:512], prefix)

    def test_duration_limit_counts_samples_in_interrupted_buffer(self):
        prefix = np.ones(1600, np.float32)
        audio = self.capture([.03] * 10, initial_audio=prefix, max_seconds=.12)
        self.assertLessEqual(audio.size, 2080)


if __name__ == "__main__":
    unittest.main()
