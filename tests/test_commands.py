"""Offline command dispatch and cancellation contracts."""
from concurrent.futures import CancelledError
import unittest

from libraries.core.arby_commands import parse_command, load_presentations, presentation_reply
from libraries.core.arby_ambient import AmbientAction
from libraries.core.arby_runtime import ArbyRuntime
from tests.test_integration import FakeBot, FakeTTS, PALETTE


class CommandTests(unittest.TestCase):
    def create(self, **kwargs):
        bot, tts = FakeBot(), FakeTTS()
        runtime = ArbyRuntime(bot, tts, emotion_colors=PALETTE,
                              minimum_display=0, **kwargs).start()
        self.addCleanup(runtime.close)
        return runtime, bot, tts

    def test_exact_commands_and_wake_prefix(self):
        self.assertEqual(parse_command('¡Arby, adiós!'), ('goodbye', None))
        self.assertEqual(parse_command('adios', voice=True), ('goodbye', None))
        self.assertIsNone(parse_command('Arby, ¿cómo se dice adiós en inglés?'))
        self.assertEqual(parse_command('¡Arby, SILENCIO!'), ('silence', None))
        self.assertEqual(parse_command('presenta a "Compañía Ágil"', voice=True),
                         ('present', 'compania agil'))
        self.assertIsNone(parse_command('silencio'))
        self.assertIsNone(parse_command('¿Qué significa Arby silencio?'))
        self.assertIsNone(parse_command('Arby silencio por favor explica qué significa'))

    def test_presentation_bypasses_model(self):
        runtime, bot, tts = self.create(presentations={'Compañía Ágil': 'Texto proporcionado.'})
        runtime.submit_voice_text('presenta a compañía ágil').result(timeout=1)
        self.assertEqual(tts.spoken, ['Texto proporcionado.'])
        self.assertEqual(bot.calls, [])

    def test_goodbye_resets_session_without_model_or_speech(self):
        runtime, bot, tts = self.create()
        runtime.submit_text('Arby adiós').result(timeout=1)
        self.assertEqual(bot.resets, 1)
        self.assertEqual(bot.calls, [])
        self.assertEqual(tts.spoken, [])

    def test_presentation_changes_eyes_for_each_block(self):
        runtime, bot, tts = self.create(presentations={'Empresa': [
            {'text': 'Primera parte.', 'eyes': 'sorprendidos'},
            {'text': 'Segunda parte.', 'eyes': 'guiño ojo'},
        ]})
        states = []
        original_speak = tts.speak
        def speak(text):
            states.append(runtime.visual.matrix_state)
            return original_speak(text)
        tts.speak = speak
        runtime.submit_text('Arby presenta a empresa').result(timeout=1)
        self.assertEqual(tts.spoken, ['Primera parte.', 'Segunda parte.'])
        self.assertEqual(states, ['sorprendidos', 'guiño ojo'])
        self.assertEqual(bot.calls, [])

    def test_presentation_validation_and_installed_catalog(self):
        self.assertIn('inge lean', load_presentations())
        for invalid in ([], [{'text': 'Hola', 'eyes': 'inexistente'}],
                        [{'text': ''}], [{'text': 'Hola', 'typo': True}]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                presentation_reply(invalid)

    def test_unknown_company_does_not_invent_speech(self):
        runtime, bot, tts = self.create()
        runtime.submit_text('Arby presenta a desconocida').result(timeout=1)
        self.assertIn('No tengo una presentación', tts.spoken[0])
        self.assertEqual(bot.calls, [])

    def test_pause_and_resume_periodic_phrases(self):
        runtime, bot, _ = self.create()
        runtime.submit_voice_text('pausa frases').result(timeout=1)
        action = AmbientAction('phrase', 'alegres', 'Invitación')
        self.assertIsNone(runtime.try_submit_ambient(action))
        runtime.submit_text('Arby reanuda frases').result(timeout=1)
        runtime.try_submit_ambient(action).result(timeout=1)
        self.assertEqual(bot.calls, [])

    def test_silence_invalidates_current_and_queued_speech(self):
        runtime, bot, tts = self.create()
        tts.finished.clear()
        active = runtime.submit_fixed_phrase('Discurso largo')
        self.assertTrue(tts.started.wait(1))
        queued = runtime.submit_fixed_phrase('Pendiente')
        runtime.submit_voice_text('silencio').result(timeout=0.1)
        for future in (active, queued):
            with self.assertRaises(CancelledError):
                future.result(timeout=1)
        self.assertEqual(tts.spoken, ['Discurso largo'])
        runtime.submit_text('Nueva pregunta').result(timeout=1)
        self.assertEqual(bot.calls, ['Nueva pregunta'])
