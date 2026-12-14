"""Deterministic command routing, independent of the language model."""
import json
from pathlib import Path
import re
import unicodedata

DEFAULT_PRESENTATIONS = Path(__file__).resolve().parents[2] / 'config' / 'arby_presentations.json'


def normalize(text):
    text = ''.join(c for c in unicodedata.normalize('NFD', text.casefold())
                   if unicodedata.category(c) != 'Mn')
    return ' '.join(re.sub(r'[^\w\s]', ' ', text).split())


def load_presentations(path=DEFAULT_PRESENTATIONS):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('Las presentaciones deben ser un objeto empresa: texto.')
    result = {}
    for name, speech in data.items():
        if not isinstance(name, str) or not normalize(name) or not isinstance(speech, str) or not speech.strip():
            raise ValueError('Cada presentación necesita empresa y texto no vacíos.')
        key = normalize(name)
        if key in result:
            raise ValueError('Hay empresas con nombres equivalentes.')
        result[key] = speech
    return result


def parse_command(text, *, voice=False):
    value = normalize(text)
    match = re.match(r'^(?:arby|arbi|barbie|army|aby|abby)\b\s*', value)
    if match:
        value = value[match.end():]
    elif not voice:
        return None
    commands = {
        'silencio': 'silence',
        'adios': 'goodbye',
        'pausa frases': 'pause_phrases', 'desactiva frases periodicas': 'pause_phrases',
        'reanuda frases': 'resume_phrases', 'activa frases periodicas': 'resume_phrases',
        'ayuda': 'help',
    }
    if value in commands:
        return commands[value], None
    match = re.fullmatch(r'presenta(?: a)? (.+)', value)
    if match:
        return 'present', match[1]
    return None
