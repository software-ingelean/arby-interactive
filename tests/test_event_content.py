"""Offline publication, persistence and event phrase contracts."""
from pathlib import Path
import tempfile
import threading
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from libraries.core.arby_content import load_content, update_content, validate_profile
from libraries.core.arby_support import configuration_revision
from libraries.core.arby_ambient import AmbientSettings, AmbientSequence


def profile(**changes):
    return {**{'id': 'feria', 'name': 'Feria de emprendimiento',
               'instructions': 'Destaca los talleres.', 'context': 'El taller de huerta empieza a las 10.',
               'greetings': ['Bienvenido a la feria.'], 'phrases': ['Conoce nuestros talleres.']}, **changes}


class EventContentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / 'settings.sqlite3'

    def test_default_preserves_installed_content_without_writing(self):
        content = load_content(self.database)
        self.assertIsNone(content['active'])
        self.assertEqual(content['profiles'][0]['name'], 'Toco Madera')
        self.assertFalse(self.database.exists())

    def test_draft_does_not_change_runtime_revision_but_publication_does(self):
        before = configuration_revision(self.database)
        update_content(profile(), database=self.database)
        self.assertEqual(configuration_revision(self.database), before)
        self.assertIsNone(load_content(self.database)['active'])
        update_content(activate=True, profile_id='feria', database=self.database)
        self.assertNotEqual(configuration_revision(self.database), before)
        self.assertEqual(load_content(self.database)['active'], profile())

    def test_runner_loads_only_the_published_profile(self):
        import run_arby
        from tests.runtime_fixture import isolate_runtime
        isolate_runtime(self, self.database)
        update_content(profile(), database=self.database)
        self.assertIsNone(run_arby.load_config().event_profile)
        update_content(activate=True, profile_id='feria', database=self.database)
        self.assertEqual(run_arby.load_config().event_profile, profile())

    def test_editing_active_draft_keeps_the_published_snapshot(self):
        update_content(profile(), database=self.database)
        update_content(activate=True, profile_id='feria', database=self.database)
        before = configuration_revision(self.database)
        update_content(profile(context='El taller ahora es a las 11.'), database=self.database)
        self.assertEqual(configuration_revision(self.database), before)
        self.assertEqual(load_content(self.database)['active']['context'], profile()['context'])
        update_content(activate=True, profile_id='feria', database=self.database)
        self.assertEqual(load_content(self.database)['active']['context'], 'El taller ahora es a las 11.')

    def test_switch_and_restore_keep_all_saved_events(self):
        update_content(profile(), database=self.database)
        update_content(profile(id='colegio', name='Visita al colegio'), database=self.database)
        update_content(activate=True, profile_id='feria', database=self.database)
        update_content(activate=True, profile_id='colegio', database=self.database)
        self.assertEqual(load_content(self.database)['active']['name'], 'Visita al colegio')
        update_content(activate=True, profile_id=None, database=self.database)
        content = load_content(self.database)
        self.assertIsNone(content['active'])
        self.assertEqual(len(content['profiles']), 3)

    def test_invalid_publication_keeps_the_previous_profile(self):
        update_content(profile(), database=self.database)
        update_content(activate=True, profile_id='feria', database=self.database)
        before = load_content(self.database)
        with self.assertRaises(ValueError):
            update_content(activate=True, profile_id='missing', database=self.database)
        self.assertEqual(load_content(self.database), before)

    def test_reject_invalid_documents_and_phrase_limits(self):
        for changes in ({'context': 'x' * 24001}, {'name': ' '}, {'greetings': []},
                        {'greetings': ['x' * 501]}, {'phrases': ['hola'] * 51},
                        {'context': 'binary\x00'}, {'id': '../event'}):
            with self.subTest(changes=next(iter(changes))), self.assertRaises(ValueError):
                validate_profile(profile(**changes))

    def test_profile_phrases_replace_installed_catalog_and_can_be_empty(self):
        settings = AmbientSettings(invitation_min_seconds=1, invitation_max_seconds=1)
        actions = []
        sequence = AmbientSequence(settings, phrases=profile()['phrases'])
        sequence.tick(0, visitor_active=False, submit=lambda action: actions.append(action))
        sequence.tick(2, visitor_active=False, submit=lambda action: actions.append(action))
        self.assertEqual([action.text for action in actions], profile()['phrases'])
        actions.clear()
        sequence = AmbientSequence(settings, phrases=[])
        sequence.tick(0, visitor_active=False, submit=lambda action: actions.append(action))
        sequence.tick(2, visitor_active=False, submit=lambda action: actions.append(action))
        self.assertFalse(actions)

    def test_visit_uses_profile_greetings_without_optional_audio_dependencies(self):
        from libraries.voice_input.arby_microphone import MicrophoneInput
        module = ModuleType('libraries.voice_input.arby_google_vad_iir')
        module.ArbyPipeline = Mock()
        runtime = Mock(visit_recorder=None)
        with patch.dict('sys.modules', {module.__name__: module}):
            microphone = MicrophoneInput(runtime, SimpleNamespace(), threading.Event(), threading.Event(),
                                         event_mode=True, greetings=profile()['greetings'])
        microphone.conversation_started()
        microphone.conversation_started()
        self.assertEqual([call.args[0] for call in runtime.submit_fixed_phrase.call_args_list],
                         profile()['greetings'] * 2)


class BaseContentTests(unittest.TestCase):
    def setUp(self):
        from libraries.core.arby_content import default_base
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / 'settings.sqlite3'
        self.base = default_base()

    def test_all_installed_context_is_loaded_for_editing(self):
        from libraries.core.arby_content import load_base_content, BASE_FIELDS
        state = load_base_content(self.database)
        self.assertEqual(set(state['draft']), set(BASE_FIELDS))
        self.assertIn('# Bloque B:', state['draft']['knowledge'])
        self.assertIsNone(state['published'])

    def test_base_draft_and_publication_are_independent_of_event_profiles(self):
        from libraries.core.arby_content import update_base_content, load_base_content
        update_content(profile(), database=self.database)
        update_content(activate=True, profile_id='feria', database=self.database)
        before = configuration_revision(self.database)
        self.base['style'] = 'Soy una planta anfitriona del colegio.'
        update_base_content(self.base, database=self.database)
        self.assertEqual(configuration_revision(self.database), before)
        self.assertIsNone(load_base_content(self.database)['published'])
        update_base_content(action='publish', database=self.database)
        self.assertNotEqual(configuration_revision(self.database), before)
        self.assertEqual(load_base_content(self.database)['published']['style'], self.base['style'])
        self.assertEqual(load_content(self.database)['active'], profile())
        self.base['style'] = 'Otro borrador.'
        update_base_content(self.base, database=self.database)
        self.assertNotEqual(load_base_content(self.database)['published']['style'], 'Otro borrador.')
        update_base_content(action='restore', database=self.database)
        state = load_base_content(self.database)
        self.assertIsNone(state['published'])
        self.assertEqual(state['draft']['style'], 'Otro borrador.')
        self.assertEqual(load_content(self.database)['active'], profile())

    def test_invalid_knowledge_cannot_replace_the_draft(self):
        from libraries.core.arby_content import update_base_content, load_base_content
        update_base_content(self.base, database=self.database)
        self.base['knowledge'] = 'Texto sin los bloques necesarios.'
        with self.assertRaisesRegex(ValueError, 'bloque A'):
            update_base_content(self.base, database=self.database)
        self.assertNotEqual(load_base_content(self.database)['draft']['knowledge'], self.base['knowledge'])

    def test_runner_uses_published_base_only(self):
        import run_arby
        from tests.runtime_fixture import isolate_runtime
        from libraries.core.arby_content import update_base_content
        isolate_runtime(self, self.database)
        update_base_content(self.base, database=self.database)
        self.assertIsNone(run_arby.load_config().base_content)
        update_base_content(action='publish', database=self.database)
        self.assertEqual(run_arby.load_config().base_content, self.base)

    def test_changed_knowledge_is_indexed_and_reused_without_model_downloads(self):
        import numpy as np
        from libraries.bot import arby_knowledge as module
        class Encoder:
            model_name = module.DEFAULT_EMBEDDING_MODEL
            tokenizer = SimpleNamespace(encode=lambda text, **kw: text.split(),
                                        decode=lambda words, **kw: ' '.join(words))
            def split_section(self, section):
                return [section]
            def encode(self, texts):
                return np.asarray([[1, float('huerta' in text)] for text in texts], dtype='float32')
        text = '# Bloque A: instrucciones permanentes\nDa la bienvenida.\n# Bloque B: conocimiento recuperable\n## Talleres\nLa huerta abre a las diez.'
        with patch.object(module, 'CpuEncoder', return_value=Encoder()), \
                patch.object(module, 'build_index', wraps=module.build_index) as build:
            store = module.knowledge_from_portal(text, self.database.parent / 'knowledge')
            cached = module.knowledge_from_portal(text, self.database.parent / 'knowledge')
        self.assertEqual(build.call_count, 1)
        self.assertIn('Da la bienvenida.', store.instructions)
        self.assertTrue(any('huerta abre a las diez' in part for part in cached.search('huerta', min_score=0)))
