"""Event drafts and an explicitly published runtime snapshot in the shared database."""
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import re
import sqlite3
import uuid

from libraries.core.arby_ambient import DEFAULT_DATABASE

MAX_CONTEXT = 24000


def default_content():
    from libraries.audio.arby_recordings import EVENT_GREETINGS, EVENT_PHRASES
    from libraries.core.arby_ambient import INVITATIONS
    base = Path(__file__).resolve().parents[1] / 'bot'
    return {'profiles': [{
        'id': 'toco-madera', 'name': 'Toco Madera',
        'instructions': 'Da la bienvenida a Toco Madera. Orienta sobre su carta y espacios según el contexto. No menciones precios. Remite al personal para reservas, alérgenos y disponibilidad.',
        'context': '\n\n'.join((base / name).read_text(encoding='utf-8') for name in ('toco_madera.md', 'menu_toco_madera.md')),
        'greetings': list(EVENT_GREETINGS),
        'phrases': [*EVENT_PHRASES, *(action.text for action in INVITATIONS)],
    }], 'active': None}


def load_content(database=DEFAULT_DATABASE):
    if Path(database).exists():
        with closing(sqlite3.connect(database, timeout=2)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='support_content'").fetchone():
                row = db.execute('SELECT value FROM support_content WHERE id=1').fetchone()
                if row:
                    return json.loads(row[0])
    return default_content()


def validate_profile(value):
    fields = {'id', 'name', 'instructions', 'context', 'greetings', 'phrases'}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError('Perfil de evento inválido.')
    if not isinstance(value['id'], str) or not re.fullmatch(r'[a-z0-9-]{1,64}', value['id']):
        raise ValueError('Identificador de evento inválido.')
    for key, limit in (('name', 100), ('instructions', 4000), ('context', MAX_CONTEXT)):
        if not isinstance(value[key], str) or len(value[key]) > limit or '\x00' in value[key]:
            raise ValueError(f'Campo inválido o demasiado largo: {key}.')
    if not value['name'].strip() or not value['context'].strip():
        raise ValueError('Escribe el nombre y el contexto del evento.')
    for key in ('greetings', 'phrases'):
        lines = value[key]
        if not isinstance(lines, list) or len(lines) > 50 or any(
                not isinstance(line, str) or not line.strip() or len(line) > 500 or '\x00' in line
                for line in lines):
            raise ValueError('Usa hasta 50 frases de máximo 500 caracteres por grupo.')
    if not value['greetings']:
        raise ValueError('Añade al menos un saludo.')
    return deepcopy(value)


def update_content(profile=None, *, activate=False, delete=False, profile_id=None, database=DEFAULT_DATABASE):
    from libraries.core.arby_support import initialize
    initialize(database)
    with closing(sqlite3.connect(database, timeout=2)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS support_content (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)')
        # Serialize draft edits and publication; a published profile is an independent copy.
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT value FROM support_content WHERE id=1').fetchone()
        content = json.loads(row[0]) if row else default_content()
        if delete:
            if not isinstance(profile_id, str) or not any(p['id'] == profile_id for p in content['profiles']):
                raise ValueError('No se encontró el evento.')
            if content['active'] and content['active']['id'] == profile_id:
                raise ValueError('Desactiva el evento antes de eliminarlo.')
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='event_schedules'").fetchone():
                for schedule in db.execute("SELECT profile,previous FROM event_schedules WHERE state IN ('pending','starting','running','ending')"):
                    if json.loads(schedule[0])['id'] == profile_id:
                        raise ValueError('Cancela la programación de este evento antes de eliminarlo.')
            content['profiles'] = [p for p in content['profiles'] if p['id'] != profile_id]
        elif activate:
            selected = next((p for p in content['profiles'] if p['id'] == profile_id), None)
            if profile_id is not None and selected is None:
                raise ValueError('No se encontró el evento.')
            content['active'] = validate_profile(selected) if selected else None
            db.execute('INSERT OR REPLACE INTO support_configuration_revision VALUES(1, ?)', (uuid.uuid4().hex,))
        else:
            profile = validate_profile(profile)
            position = next((i for i, item in enumerate(content['profiles']) if item['id'] == profile['id']), None)
            if position is None:
                if len(content['profiles']) >= 30:
                    raise ValueError('Puedes guardar hasta 30 eventos.')
                content['profiles'].append(profile)
            else:
                content['profiles'][position] = profile
        db.execute('INSERT OR REPLACE INTO support_content VALUES(1, ?)', (json.dumps(content, ensure_ascii=False),))
    return content


BASE_FIELDS = {
    'office_phrases': ('Frases cuando está libre en oficina', 25050),
    'style': ('Identidad y comportamiento en oficina', 20000),
    'conversation_style': ('Forma de conversar en oficina', 20000),
    'event_style': ('Comportamiento en evento sin perfil seleccionado', 20000),
    'profile_event_style': ('Comportamiento común de los perfiles de evento', 20000),
    'clarification': ('Qué hacer cuando no entiende una pregunta', 10000),
    'knowledge': ('Conocimiento completo de Arby y la organización', 200000),
    'venue': ('Ficha del lugar sin perfil seleccionado', 50000),
    'menu': ('Carta y productos sin perfil seleccionado', 50000),
}


def default_base():
    from libraries.core.arby_ambient import OFFICE_PHRASES
    base = Path(__file__).resolve().parents[1] / 'bot'
    seed = json.loads((base / 'content_defaults.json').read_text(encoding='utf-8'))
    return {**seed,
            'office_phrases': '\n'.join(OFFICE_PHRASES),
            'knowledge': (base / 'contexto_arby.md').read_text(encoding='utf-8'),
            'venue': (base / 'toco_madera.md').read_text(encoding='utf-8'),
            'menu': (base / 'menu_toco_madera.md').read_text(encoding='utf-8')}


def load_base_content(database=DEFAULT_DATABASE):
    if Path(database).exists():
        with closing(sqlite3.connect(database, timeout=2)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='support_base_content'").fetchone():
                row = db.execute('SELECT value FROM support_base_content WHERE id=1').fetchone()
                if row:
                    return _upgrade_base_state(json.loads(row[0]))
    return {'draft': default_base(), 'published': None}


def _upgrade_base_state(state):
    """Keep saved drafts and publications compatible with the new office field."""
    from libraries.core.arby_ambient import OFFICE_PHRASES
    for key in ('draft', 'published'):
        if state[key] is not None:
            state[key].setdefault('office_phrases', '\n'.join(OFFICE_PHRASES))
    return state


def office_phrase_lines(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


def validate_base(value):
    from libraries.bot.arby_knowledge import parse_context_text
    if not isinstance(value, dict) or set(value) != set(BASE_FIELDS):
        raise ValueError('El contexto base debe incluir todos sus apartados.')
    for key, (label, limit) in BASE_FIELDS.items():
        if not isinstance(value[key], str) or len(value[key]) > limit or '\x00' in value[key]:
            raise ValueError(f'Revisa {label}: máximo {limit} caracteres de texto.')
    phrases = office_phrase_lines(value['office_phrases'])
    if len(phrases) > 50 or any(len(phrase) > 500 for phrase in phrases):
        raise ValueError('Usa hasta 50 frases de oficina, de máximo 500 caracteres cada una.')
    parse_context_text(value['knowledge'])
    return deepcopy(value)


def update_base_content(draft=None, *, action='save', database=DEFAULT_DATABASE):
    from libraries.core.arby_support import initialize
    if action not in ('save', 'publish', 'restore'):
        raise ValueError('Acción de contexto base inválida.')
    if action == 'save':
        draft = validate_base(draft)
    initialize(database)
    with closing(sqlite3.connect(database, timeout=2)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS support_base_content (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)')
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT value FROM support_base_content WHERE id=1').fetchone()
        state = _upgrade_base_state(json.loads(row[0])) if row else {'draft': default_base(), 'published': None}
        if action == 'save':
            state['draft'] = draft
        else:
            state['published'] = validate_base(state['draft']) if action == 'publish' else None
            db.execute('INSERT OR REPLACE INTO support_configuration_revision VALUES(1, ?)', (uuid.uuid4().hex,))
        db.execute('INSERT OR REPLACE INTO support_base_content VALUES(1, ?)', (json.dumps(state, ensure_ascii=False),))
    return state
