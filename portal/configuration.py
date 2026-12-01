"""Administrator settings editor: portal storage is the only runtime source."""
from contextlib import closing
import json
import socket
import threading
import uuid

from libraries.core.arby_config import FIELDS, parse_config, normalize_legacy_controls
from libraries.core.arby_configuration import (
    EXTRA_FIELDS, EXTRA_DEFAULTS, LOG_LEVELS, PROJECT_ENVIRONMENT,
    ensure_configuration, load_extra, variable_for, write_extra,
)
from libraries.core.arby_support import connect, load_overrides, validate_controls
from portal.configuration_help import CATEGORIES, field_help

ESP32_DISTANCE_PORT = 5007
ESP32_SETTINGS = {'proximity_distance_cm', 'proximity_esp32_ip'}
_distance_sync_lock = threading.Lock()


def send_proximity_distance(database):
    # Send the latest committed settings without holding a SQLite write lock.
    with _distance_sync_lock:
        config = parse_config(load_overrides(database), {})
        if config.proximity_distance_mm is None:
            return None
        if config.proximity_esp32_ip is None:
            return 'missing_ip'
        payload = json.dumps({'umbral': config.proximity_distance_mm}, separators=(',', ':')).encode('utf-8')
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                udp.settimeout(1.0)
                udp.connect((config.proximity_esp32_ip, ESP32_DISTANCE_PORT))
                udp.send(payload)
                ack = json.loads(udp.recv(128))
                if isinstance(ack, dict) and ack.get('mensaje') == 'ok':
                    return 'confirmed'
        except (OSError, ValueError):
            pass
        return 'unconfirmed'


def describe(database, environment_path=PROJECT_ENVIRONMENT, system=None):
    migration = ensure_configuration(database, environment_path, system)
    controls = load_overrides(database)
    config = parse_config(controls, {})
    fields = []
    for key, (kind, default, choices) in FIELDS.items():
        fields.append({'key': key, 'variable': variable_for(key), 'type': kind.__name__,
                       'choices': (10, 20, 40) if key == 'mic_block_ms' else choices,
                       'default': default, 'value': getattr(config, key),
                       'source': 'portal' if key in controls else 'default',
                       'overridden': key in controls, 'secret': False, **field_help(key)})
    extra = load_extra(database)
    for key, secret in EXTRA_FIELDS.items():
        default = EXTRA_DEFAULTS[key]
        value = extra.get(key, default)
        kind = bool if key == 'ARBY_SUPPORT' else str
        if kind is bool:
            value = value.lower() in ('true', '1', 'yes', 'on')
            default = default == 'true'
        fields.append({'key': key, 'variable': key, 'type': kind.__name__,
                       'value': None if secret else value,
                       'source': 'portal' if key in extra else 'default',
                       'secret': secret, 'overridden': key in extra,
                       'configured': bool(value) if secret else None,
                       'choices': LOG_LEVELS if key == 'ARBY_LOG_LEVEL' else None,
                       'default': None if secret else default, **field_help(key)})
    return {'fields': fields, 'categories': CATEGORIES, 'storage': migration,
            'proximity_sensor_implemented': True}


def save_configuration(payload, database, environment_path=PROJECT_ENVIRONMENT, system=None):
    if not isinstance(payload, dict) or set(payload) - {'values', 'reset'}:
        raise ValueError('Configuración avanzada no permitida.')
    values, reset = payload.get('values', {}), payload.get('reset', [])
    if not isinstance(values, dict) or not isinstance(reset, list) or any(not isinstance(k, str) for k in reset):
        raise ValueError('Configuración avanzada no válida.')
    known = set(FIELDS) | set(EXTRA_FIELDS)
    if set(values) - known or set(reset) - known or set(values) & set(reset):
        raise ValueError('Opción avanzada no permitida.')
    ensure_configuration(database, environment_path, system)
    with closing(connect(database)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        # Read under the same lock to preserve simultaneous administrator edits.
        row = db.execute('SELECT value FROM support_settings WHERE id=1').fetchone()
        controls = normalize_legacy_controls(json.loads(row['value'])) if row else {}
        extra = load_extra(database)
        for key in reset:
            (controls if key in FIELDS else extra).pop(key, None)
        for key, value in values.items():
            if key in FIELDS:
                controls[key] = value
            elif key == 'ARBY_SUPPORT':
                if type(value) is not bool:
                    raise ValueError('Publicar estado requiere verdadero o falso.')
                extra[key] = 'true' if value else 'false'
            elif not isinstance(value, str) or len(value) > 4096 or any(c in value for c in '\r\n\x00'):
                raise ValueError(f'Valor inválido: {key}.')
            elif key == 'ARBY_LOG_LEVEL' and value not in LOG_LEVELS:
                raise ValueError('Nivel de registro no permitido.')
            else:
                extra[key] = value
        controls = validate_controls(controls)
        parse_config(controls, {})
        edited = set(values) | set(reset)
        if edited & EXTRA_FIELDS.keys():
            write_extra(extra, database)
        db.execute('INSERT OR REPLACE INTO support_settings VALUES(1, ?)', (json.dumps(controls),))
        if edited - ESP32_SETTINGS:
            db.execute('INSERT OR REPLACE INTO support_configuration_revision VALUES(1, ?)', (uuid.uuid4().hex,))
    return send_proximity_distance(database)
