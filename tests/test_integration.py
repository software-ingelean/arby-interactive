"""Offline contracts for queueing, coordinated colors, cleanup and startup."""
from concurrent.futures import CancelledError, Future
import sys
import threading
import unittest
from unittest.mock import Mock, patch

from libraries.audio.arby_recordings import EVENT_PHRASES, BOT_ERROR, BOT_TRY_LATER, REPEAT_QUESTION
from libraries.core.arby_ambient import AmbientSequence, AmbientSettings, INVITATIONS
from libraries.core.arby_runtime import ArbyRuntime, validate_reply
from libraries.leds.arby_strip_led import LedStripController, StripConfig
from libraries.eyes.matrix_output import MatrixOutput
import run_arby
from tests.runtime_fixture import isolate_runtime
from libraries.simulation.arby_memory_pixels import MemoryPixels


class AmbientPhraseTests(unittest.TestCase):
    def test_disabled_periodic_phrases_never_submit_in_office_mode(self):
        scheduler = AmbientSequence(AmbientSettings(phrases_enabled=False))
        submit = Mock()
        for now in (0, 300, 900, 86400):
            scheduler.tick(now, visitor_active=False, submit=submit)
        submit.assert_not_called()

    def test_periodic_phrase_interval_uses_saved_range(self):
        rng = Mock()
        rng.uniform.return_value = 25
        scheduler = AmbientSequence(AmbientSettings(invitation_min_seconds=20, invitation_max_seconds=30), rng=rng)
        submit = Mock(return_value=Future())
        scheduler.tick(0, visitor_active=False, submit=submit)
        scheduler.tick(24, visitor_active=False, submit=submit)
        submit.assert_not_called()
        scheduler.tick(25, visitor_active=False, submit=submit)
        submit.assert_called_once()
        rng.uniform.assert_called_once_with(20, 30)

    def test_activity_restarts_countdown_and_playback_completion_starts_next_interval(self):
        scheduler = AmbientSequence(AmbientSettings(invitation_min_seconds=300, invitation_max_seconds=300))
        submitted = []

        def submit(action):
            future = Future()
            submitted.append((action, future))
            return future

        def tick(now, active=False):
            scheduler.tick(now, visitor_active=active, submit=submit)

        tick(0)
        tick(299, active=True)
        tick(305, active=True)
        tick(306)
        tick(605.999)
        self.assertEqual(submitted, [])
        tick(606)
        self.assertEqual(submitted[0][0].text, EVENT_PHRASES[0])
        tick(612)
        self.assertEqual(len(submitted), 1)
        submitted[0][1].set_result(None)
        tick(613)
        tick(912.999)
        self.assertEqual(len(submitted), 1)
        tick(913)
        self.assertEqual(submitted[1][0].text, EVENT_PHRASES[1])

    def test_rotation_plays_event_phrases_and_invitations_in_order(self):
        settings = AmbientSettings(mode="evento", gesture_min_seconds=20000,
                                   gesture_max_seconds=20000, invitation_min_seconds=300, invitation_max_seconds=300)
        scheduler = AmbientSequence(settings)
        expected = [*EVENT_PHRASES, *(action.text for action in INVITATIONS)]
        spoken = []

        def submit(action):
            self.assertEqual(action.kind, "phrase")
            spoken.append(action.text)
            future = Future()
            future.set_result(None)
            return future

        scheduler.tick(0, visitor_active=False, submit=submit)
        for index in range(1, len(expected) + 2):
            scheduler.tick(index * 301 - 1, visitor_active=False, submit=submit)
            scheduler.tick(index * 301, visitor_active=False, submit=submit)
        self.assertEqual(len(spoken), len(expected) + 1)
        self.assertEqual(spoken[:-1], expected)
        self.assertEqual(spoken[-1], spoken[0])


PALETTE = {"alegres": (0, 255, 80), "enojado": (255, 0, 0)}


def make_reply(text="Hello", state="enojado"):
    r, g, b = PALETTE[state]
    return {"matrix_state": state, "strip_led": {
        "color": {"r": r, "g": g, "b": b}, "mood": state}, "response": text}


class FakeBot:
    def __init__(self):
        self.calls = []
        self.resets = 0
        self.closed = False

    def respond(self, text):
        self.calls.append(text)
        return make_reply(text)

    def reset_session(self):
        self.resets += 1

    def close(self):
        self.closed = True


class FakeTTS:
    last_error = None

    def __init__(self):
        self.spoken = []
        self.started = threading.Event()
        self.finished = threading.Event()
        self.finished.set()
        self.closed = False
        self.stops = 0

    def speak(self, text):
        self.spoken.append(text)
        self.started.set()
        return True

    def wait(self, timeout=None):
        return self.finished.wait(timeout)

    def stop(self):
        self.stops += 1
        self.finished.set()
        return True

    def close(self):
        self.closed = True


class RuntimeTests(unittest.TestCase):
    def create(self, bot=None, tts=None, **kwargs):
        bot, tts = bot or FakeBot(), tts or FakeTTS()
        runtime = ArbyRuntime(bot, tts, emotion_colors=PALETTE, minimum_display=0, **kwargs).start()
        self.addCleanup(runtime.close)
        return runtime, bot, tts

    def test_end_sound_waits_for_current_reply(self):
        tts = FakeTTS()
        tts.finished.clear()
        play = Mock()
        runtime, _, _ = self.create(tts=tts, play_ambient_clip=play)
        reply = runtime.submit_text("Cuéntame algo")
        self.assertTrue(tts.started.wait(1))
        end = runtime.end_voice_conversation(reset=True)
        play.assert_not_called()
        self.assertFalse(end.done())

        tts.finished.set()
        reply.result(timeout=1)
        end.result(timeout=1)
        play.assert_called_once_with("conversation_end", runtime._stop)
        self.assertEqual(tts.stops, 0)

    def test_emotion_and_rgb_stay_active_until_playback_finishes(self):
        tts = FakeTTS()
        tts.finished.clear()
        runtime, bot, tts = self.create(tts=tts)
        future = runtime.submit_text("First turn")
        self.assertTrue(tts.started.wait(1))
        visual = runtime.visual
        self.assertEqual((visual.matrix_state, visual.color, visual.phase),
                         ("enojado", (255, 0, 0), "speaking"))
        self.assertFalse(future.done())
        tts.finished.set()
        self.assertEqual(future.result(timeout=1), validate_reply(make_reply("First turn")))
        runtime._queue.join()
        self.assertEqual(runtime.visual.matrix_state, "default")

    def test_fixed_phrase_is_serialized_and_bypasses_gemini(self):
        tts = FakeTTS()
        tts.finished.clear()
        runtime, bot, tts = self.create(tts=tts)
        first = runtime.submit_text("Question")
        self.assertTrue(tts.started.wait(1))
        fixed = runtime.submit_fixed_phrase("Touch phrase")
        self.assertEqual(tts.spoken, ["Question"])
        tts.finished.set()
        first.result(timeout=1)
        self.assertEqual(fixed.result(timeout=1)["response"], "Touch phrase")
        self.assertEqual(bot.calls, ["Question"])
        self.assertEqual(tts.spoken, ["Question", "Touch phrase"])

    def test_loading_is_visible_while_bot_blocks(self):
        entered, release = threading.Event(), threading.Event()
        bot = FakeBot()
        def respond(text):
            entered.set()
            if not release.wait(2):
                raise TimeoutError()
            return make_reply(text)
        bot.respond = respond
        runtime, _, _ = self.create(bot=bot)
        try:
            future = runtime.submit_text("Wait")
            self.assertTrue(entered.wait(1))
            self.assertEqual(runtime.visual.phase, "loading")
            self.assertEqual(runtime.visual.matrix_state, "cargando")
        finally:
            release.set()
        future.result(timeout=1)

    def test_reset_is_ordered_and_does_not_speak(self):
        runtime, bot, tts = self.create()
        runtime.reset_session().result(timeout=1)
        self.assertEqual(bot.resets, 1)
        self.assertEqual(tts.spoken, [])

    def test_bad_rgb_never_reaches_tts_and_worker_recovers(self):
        bot = FakeBot()
        good = make_reply()
        bad = make_reply()
        bad["strip_led"]["color"]["r"] = 999
        bot.respond = lambda text: bad if text == "bad" else good
        runtime, bot, tts = self.create(bot=bot)
        failed = runtime.submit_text("bad")
        failed.result(timeout=1)
        self.assertTrue(failed.retry_requested)
        success = runtime.submit_text("good")
        success.result(timeout=1)
        self.assertFalse(success.retry_requested)
        self.assertEqual(tts.spoken, [BOT_ERROR, BOT_TRY_LATER, "Hello"])

    def test_query_exception_speaks_fallback_once_and_worker_recovers(self):
        bot = FakeBot()
        def respond(text):
            if text == 'fail':
                raise TimeoutError('private provider details')
            return make_reply(text)
        bot.respond = respond
        runtime, _, tts = self.create(bot=bot)
        future = runtime.submit_text('fail')
        reply = future.result(timeout=1)
        self.assertTrue(future.retry_requested)
        self.assertEqual(tts.spoken, [BOT_ERROR, BOT_TRY_LATER])
        self.assertNotIn('private', reply['response'])
        runtime.submit_text('recovered').result(timeout=1)
        self.assertEqual(tts.spoken[-1], 'recovered')

    def test_existing_bot_fallback_is_not_announced_twice(self):
        bot = FakeBot()
        bot.last_error = 'TimeoutError'
        bot.respond = lambda text: {'segments': [
            {'matrix_state': 'pensativos', 'strip_led': {'color': {'r': 120, 'g': 60, 'b': 255}, 'mood': 'pensativos'}, 'response': BOT_ERROR},
            {'matrix_state': 'duda', 'strip_led': {'color': {'r': 255, 'g': 180, 'b': 0}, 'mood': 'duda'}, 'response': BOT_TRY_LATER},
        ]}
        runtime, _, tts = self.create(bot=bot)
        future = runtime.submit_text('question')
        future.result(timeout=1)
        self.assertTrue(future.retry_requested)
        self.assertEqual(tts.spoken, [BOT_ERROR, BOT_TRY_LATER])

    def test_clarification_response_requests_followup_without_error(self):
        bot = FakeBot()
        reply = make_reply(REPEAT_QUESTION)
        bot.respond = lambda text: reply
        runtime, _, tts = self.create(bot=bot)
        future = runtime.submit_text('unclear')
        future.result(timeout=1)
        self.assertTrue(future.retry_requested)
        self.assertEqual(tts.spoken, [REPEAT_QUESTION])

    def test_split_clarification_uses_one_recordable_prompt(self):
        bot = FakeBot()
        first = make_reply('Perdón, no te escuché bien.')
        second = make_reply('¿Me lo repites?')
        bot.respond = lambda text: {'segments': [first, second]}
        runtime, _, tts = self.create(bot=bot)
        future = runtime.submit_text('unclear')
        future.result(timeout=1)
        self.assertTrue(future.retry_requested)
        self.assertEqual(tts.spoken, [REPEAT_QUESTION])

    def test_broken_audio_does_not_recursively_speak_an_error(self):
        tts = FakeTTS()
        attempts = []
        def broken_speak(text):
            attempts.append(text)
            raise RuntimeError('speaker unavailable')
        tts.speak = broken_speak
        runtime, bot, _ = self.create(tts=tts)
        future = runtime.submit_text('valid question')
        with self.assertRaises(RuntimeError):
            future.result(timeout=1)
        self.assertEqual(attempts, ['valid question'])
        self.assertFalse(future.retry_requested)
        self.assertEqual(bot.calls, ['valid question'])

    def test_reported_tts_failure_is_not_a_successful_repeat_prompt(self):
        from libraries.core.arby_response import EMOTION_COLORS
        tts = FakeTTS()
        tts.last_error = 'synthesis failed'
        runtime = ArbyRuntime(FakeBot(), tts, emotion_colors=EMOTION_COLORS, minimum_display=0).start()
        self.addCleanup(runtime.close)
        future = runtime.submit_fixed_phrase(REPEAT_QUESTION, state='duda')
        with self.assertRaisesRegex(RuntimeError, 'reproducir'):
            future.result(timeout=1)
        self.assertEqual(tts.spoken, [REPEAT_QUESTION])

    def test_close_cancels_pending_and_prevents_late_speech(self):
        entered, release = threading.Event(), threading.Event()
        bot = FakeBot()
        def respond(text):
            entered.set()
            release.wait(2)
            return make_reply()
        bot.respond = respond
        runtime, bot, tts = self.create(bot=bot)
        active = runtime.submit_text("Active")
        self.assertTrue(entered.wait(1))
        queued = runtime.submit_fixed_phrase("Pending")
        self.assertFalse(runtime.close(timeout=0.01))
        self.assertTrue(queued.cancelled())
        release.set()
        self.assertTrue(runtime.close(timeout=1))
        with self.assertRaises(CancelledError):
            active.result(timeout=1)
        self.assertEqual(tts.spoken, [])
        self.assertTrue(bot.closed)
        self.assertTrue(tts.closed)

    def test_bounded_queue_rejects_excess_input(self):
        tts = FakeTTS()
        tts.finished.clear()
        runtime, _, _ = self.create(tts=tts, queue_size=1)
        active = runtime.submit_text("Active")
        self.assertTrue(tts.started.wait(1))
        waiting = runtime.submit_text("Waiting")
        with self.assertRaises(RuntimeError):
            runtime.submit_text("Excess")
        tts.finished.set()
        active.result(timeout=1)
        waiting.result(timeout=1)

    def test_invalid_mood_rejected(self):
        reply = make_reply()
        reply["strip_led"]["mood"] = "alegres"
        with self.assertRaises(ValueError):
            validate_reply(reply)


class SupportVisualTests(unittest.TestCase):
    def test_light_demo_preserves_color_and_cancels_only_its_future(self):
        from concurrent.futures import Future
        from libraries.core.arby_ambient import AmbientAction
        started = threading.Event()
        runtime = ArbyRuntime(FakeBot(), FakeTTS(), emotion_colors=PALETTE,
                              minimum_display=0, play_ambient_clip=lambda *args: None)
        original = runtime._set_visual
        def visual(state, color, phase):
            original(state, color, phase)
            if phase == 'speaking':
                started.set()
        runtime._set_visual = visual
        runtime.start()
        self.addCleanup(runtime.close)
        future = runtime.try_submit_ambient(AmbientAction('lights', 'default', duration_seconds=3, color=(255, 0, 0)))
        self.assertTrue(started.wait(1))
        self.assertEqual(runtime.visual.color, (255, 0, 0))
        self.assertFalse(runtime.capture_blocked)
        self.assertFalse(runtime.cancel_ambient(Future()))
        self.assertTrue(runtime.cancel_ambient(future))
        with self.assertRaises(CancelledError):
            future.result(timeout=1)
        runtime._queue.join()
        self.assertEqual(runtime.visual.phase, 'idle')



class FakePixels(MemoryPixels):
    def __init__(self, count):
        super().__init__(count)
        self.shown = 0
        self.deinitialized = False

    def show(self):
        self.shown += 1

    def deinit(self):
        self.deinitialized = True


class StripTests(unittest.TestCase):
    def test_rgb_brightness_and_cleanup(self):
        pixels = FakePixels(55)
        strip = LedStripController(pixels=pixels)
        strip.set_visual((255, 0, 0), "speaking", now=0)
        strip.update(0.2)
        self.assertEqual(pixels.values, [(255, 0, 0)] * 55)
        self.assertEqual(pixels.brightness, 0.2)
        strip.close()
        strip.close()
        self.assertEqual(pixels.values, [(0, 0, 0)] * 55)
        self.assertTrue(pixels.deinitialized)

    def test_expansion_supports_even_and_odd_strips(self):
        for count in (1, 2, 54, 55):
            for effect in ("center_out", "ripple"):
                pixels = FakePixels(count)
                strip = LedStripController(StripConfig(led_count=count, response_effect=effect), pixels=pixels)
                strip.set_visual((0, 255, 80), "speaking", now=0)
                for step in range(35):
                    strip.update(step * .04)
                    self.assertTrue(all(0 <= c <= 255 for rgb in pixels.values for c in rgb))
                strip.close()

    def test_loading_animation_moves_without_sleeping(self):
        pixels = FakePixels(55)
        strip = LedStripController(pixels=pixels)
        strip.set_visual((0, 255, 80), "loading", now=0)
        strip.update(0)
        before = list(pixels.values)
        strip.update(.4)
        self.assertNotEqual(before, pixels.values)
        strip.close()


class RunnerTests(unittest.TestCase):
    def setUp(self):
        isolate_runtime(self)
        self.env = patch.dict("os.environ", {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.argv = patch.object(sys, "argv", ["run_arby.py"])
        self.argv.start()
        self.addCleanup(self.argv.stop)
        self.dotenv = patch.object(run_arby, "load_environment")
        self.dotenv.start()
        self.addCleanup(self.dotenv.stop)

    def test_typed_environment_settings(self):
        with patch.dict("os.environ", {"ARBY_BOT_TIMEOUT": "60", "ARBY_STRIP": "true",
                                      "ARBY_STRIP_LEDS": "82", "ARBY_EYES": "none",
                                      "GEMINI_MODEL": "test-model"}):
            config = run_arby.load_config()
        self.assertEqual(config.bot_timeout, 60)
        self.assertTrue(config.strip)
        self.assertEqual(config.strip_leds, 82)
        self.assertEqual(config.model, "test-model")
        self.assertEqual(config.eyes, "none")

    def test_invalid_environment_rejected_before_startup(self):
        for variable, values in {"ARBY_BOT_TIMEOUT": ("0", "-1", "nan", "inf"),
                                 "ARBY_STRIP": ("maybe",), "ARBY_EYES": ("invalid",),
                                 "ARBY_STRIP_LEDS": ("abc", "0")}.items():
            for value in values:
                with self.subTest(variable=variable, value=value), patch.dict("os.environ", {variable: value}):
                    with self.assertRaisesRegex(ValueError, variable):
                        run_arby.load_config()
                    with patch("builtins.print"):
                        self.assertEqual(run_arby.main(), 2)

    def test_arguments_rejected(self):
        with patch.object(sys, "argv", ["run_arby.py", "--eyes", "none"]), patch("builtins.print"):
            self.assertEqual(run_arby.main(), 2)

    def test_offline_console_drains_input_before_eof(self):
        with patch.dict("os.environ", {"ARBY_DEMO": "true", "ARBY_MUTE": "true", "ARBY_EYES": "none"}):
            with patch("builtins.input", side_effect=["enojado", "/frase Test", EOFError]), patch("builtins.print") as printer:
                code = run_arby.main()
        self.assertEqual(code, 0)
        messages = " ".join(str(call) for call in printer.call_args_list)
        self.assertIn("expresión enojado", messages)
        self.assertIn("Arby: Test", messages)

    def test_trill_and_console_run_together(self):
        sensor = Mock()
        reactions = Mock()
        with patch.dict("os.environ", {"ARBY_TRILL": "true", "ARBY_DEMO": "true",
                                      "ARBY_MUTE": "true", "ARBY_EYES": "none"}), \
                patch("libraries.core.arby_touch.TrillReader", return_value=sensor), \
                patch("libraries.core.arby_touch.TouchReactions", return_value=reactions), \
                patch("builtins.input", side_effect=["enojado", "salir"]), \
                patch("builtins.print") as printer:
            self.assertEqual(run_arby.main(), 0)
        self.assertIn("expresión enojado", " ".join(str(c) for c in printer.call_args_list))
        reactions.update.assert_called()
        sensor.close.assert_called_once()

    def test_trill_does_not_replace_gemini_with_demo(self):
        with patch.dict("os.environ", {"ARBY_TRILL": "true", "ARBY_EYES": "none"}), \
                patch("libraries.core.arby_touch.TrillReader", return_value=Mock()), \
                patch("builtins.print") as printer:
            self.assertEqual(run_arby.main(), 1)
        self.assertIn("Configura GEMINI_API_KEY", " ".join(str(c) for c in printer.call_args_list))

    def test_console_waits_for_playback_and_prints_before_next_prompt(self):
        bot, tts = FakeBot(), FakeTTS()
        tts.finished.clear()
        runtime = ArbyRuntime(bot, tts, emotion_colors=PALETTE,
                              minimum_display=0).start()
        stop, done = threading.Event(), threading.Event()
        prompts = []

        def read_input(prompt):
            prompts.append(prompt)
            if len(prompts) == 1:
                return "/frase Hola"
            self.assertTrue(tts.finished.is_set())
            messages = " ".join(str(call) for call in printer.call_args_list)
            self.assertIn("Arby: Hola", messages)
            raise EOFError

        try:
            with patch("builtins.input", side_effect=read_input), patch("builtins.print") as printer:
                reader = threading.Thread(target=run_arby._console,
                                          args=(runtime, stop, done), daemon=True)
                reader.start()
                self.assertTrue(tts.started.wait(1))
                self.assertFalse(done.wait(0.1))
                self.assertEqual(len(prompts), 1)
                tts.finished.set()
                self.assertTrue(done.wait(1))
                reader.join(1)
                self.assertEqual(len(prompts), 2)
        finally:
            stop.set()
            runtime.close()

    def test_matrix_requires_confirmed_mapping(self):
        with patch.dict("os.environ", {"ARBY_EYES": "matrix"}):
            with self.assertRaisesRegex(ValueError, "ARBY_MULTIPLEXING"):
                run_arby.load_config()

    def test_matrix_rejects_conflicting_strip_gpio(self):
        with patch.dict("os.environ", {"ARBY_EYES": "matrix", "ARBY_MULTIPLEXING": "1",
                                      "ARBY_STRIP": "true", "ARBY_STRIP_GPIO": "18"}):
            with self.assertRaisesRegex(ValueError, "ARBY_STRIP_GPIO"):
                run_arby.load_config()

    def test_driver_disables_hardware_pulsing_for_shared_pwm(self):
        from types import SimpleNamespace
        class Canvas:
            pass
        class Matrix:
            def __init__(self, options):
                self.options = options
                self.width, self.height = 64, 32
            def CreateFrameCanvas(self):
                return Canvas()
            def Clear(self):
                pass
        driver = SimpleNamespace(RGBMatrix=Matrix, RGBMatrixOptions=SimpleNamespace)
        with patch.dict(sys.modules, {"rgbmatrix": driver}):
            output = MatrixOutput(multiplexing=1, disable_hardware_pulsing=True)
            self.assertTrue(output.matrix.options.disable_hardware_pulsing)
            output.close()


if __name__ == "__main__":
    unittest.main()
