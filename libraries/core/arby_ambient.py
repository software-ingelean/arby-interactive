"""Persist the operating mode and schedule idle actions for Arby."""

import argparse
from concurrent.futures import Future
from contextlib import closing
from dataclasses import dataclass
import math
import os
from pathlib import Path
from random import Random
import sqlite3
import subprocess
import time
from typing import Callable

from libraries.audio.arby_recordings import EVENT_PHRASES


DEFAULT_DATABASE = Path(__file__).resolve().parents[2] / "config" / "arby_settings.sqlite3"
CLIP_DIRECTORY = DEFAULT_DATABASE.parents[1] / "assets" / "ambient"
MODES = ("oficina", "evento")
# Solo el cierre: 0.0 = silencio, 0.2 = 20 %, 0.5 = 50 %, 1.0 = 100 %.
CONVERSATION_END_VOLUME = 0.7


@dataclass(frozen=True)
class AmbientSettings:
    mode: str = "oficina"
    gesture_min_seconds: float = 60
    gesture_max_seconds: float = 120
    invitation_min_seconds: float = 300
    invitation_max_seconds: float = 420
    phrases_enabled: bool = True

    def __post_init__(self):
        if type(self.phrases_enabled) is not bool:
            raise ValueError("La opción de frases periódicas debe ser booleana.")
        if self.mode not in MODES:
            raise ValueError("El modo debe ser oficina o evento.")
        for low, high in (self.gesture_range, self.invitation_range):
            if not (math.isfinite(low) and math.isfinite(high) and 1 <= low <= high):
                raise ValueError("Cada intervalo requiere 1 <= mínimo <= máximo, en segundos finitos.")

    @property
    def gesture_range(self):
        return self.gesture_min_seconds, self.gesture_max_seconds

    @property
    def invitation_range(self):
        return self.invitation_min_seconds, self.invitation_max_seconds


def load_ambient_settings(database=DEFAULT_DATABASE):
    """Load one startup snapshot. A fresh installation starts in office mode."""
    path = Path(database).resolve()
    if not path.exists():
        return AmbientSettings()
    # Reads may first need to roll back a hot journal after a process crash.
    # Allow recovery, but do not create a missing database here.
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as connection:
        columns = {row[1] for row in connection.execute('PRAGMA table_info(arby_ambient_settings)')}
        enabled = connection.execute('SELECT phrases_enabled FROM arby_ambient_settings WHERE id=1').fetchone() if 'phrases_enabled' in columns else None
        row = connection.execute(
            """SELECT mode, gesture_min_seconds, gesture_max_seconds,
                      invitation_min_seconds, invitation_max_seconds
               FROM arby_ambient_settings WHERE id = 1"""
        ).fetchone()
    if row is None:
        raise ValueError("La base de datos no tiene configuración de Arby.")
    return AmbientSettings(*row, phrases_enabled=bool(enabled[0]) if enabled else True)


def save_ambient_settings(settings: AmbientSettings, database=DEFAULT_DATABASE):
    """Create or atomically update the singleton configuration row."""
    path = Path(database)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS arby_ambient_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                mode TEXT NOT NULL CHECK (mode IN ('oficina', 'evento')),
                gesture_min_seconds REAL NOT NULL CHECK (gesture_min_seconds >= 1),
                gesture_max_seconds REAL NOT NULL CHECK (gesture_max_seconds >= gesture_min_seconds),
                invitation_min_seconds REAL NOT NULL CHECK (invitation_min_seconds >= 1),
                invitation_max_seconds REAL NOT NULL CHECK (invitation_max_seconds >= invitation_min_seconds)
            )"""
        )
        columns = {row[1] for row in connection.execute('PRAGMA table_info(arby_ambient_settings)')}
        if 'phrases_enabled' not in columns:
            connection.execute('ALTER TABLE arby_ambient_settings ADD COLUMN phrases_enabled INTEGER NOT NULL DEFAULT 1 CHECK(phrases_enabled IN (0,1))')
        connection.execute(
            """INSERT INTO arby_ambient_settings
               (id, mode, gesture_min_seconds, gesture_max_seconds,
                invitation_min_seconds, invitation_max_seconds, phrases_enabled)
               VALUES (1, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                   mode = excluded.mode,
                   gesture_min_seconds = excluded.gesture_min_seconds,
                   gesture_max_seconds = excluded.gesture_max_seconds,
                   invitation_min_seconds = excluded.invitation_min_seconds,
                   invitation_max_seconds = excluded.invitation_max_seconds,
                   phrases_enabled = excluded.phrases_enabled""",
            (settings.mode, *settings.gesture_range, *settings.invitation_range, settings.phrases_enabled),
        )


@dataclass(frozen=True)
class AmbientAction:
    kind: str
    matrix_state: str
    text: str = ""
    duration_seconds: float = 0
    color: tuple[int, int, int] | None = None


GESTURES = (
    AmbientAction("eyes", "guiño ojo", duration_seconds=1.8),
    AmbientAction("whistle", "alegres"),
    AmbientAction("hum", "alegres"),
    AmbientAction("eyes", "locos", duration_seconds=2),
)
INVITATIONS = (
    AmbientAction("phrase", "alegres", "¡Bienvenido a Toco Madera! Si quieres conversar, aquí está Arby."),
    AmbientAction("phrase", "alegres", "¿Miramos la carta de Toco Madera? Cuéntame qué se te antoja."),
    AmbientAction("phrase", "alegres", "Estoy aquí gracias a Toco Madera, INGE-LEAN y Arbilito Frutal. ¡Ven y charlamos!"),
)
OFFICE_PHRASES = (
    "Hola, soy Arby. Si quieres conversar, dime mi nombre y te escucho.",
    "¿Cómo va tu día? Aquí estoy si te apetece hacer una pausa y conversar.",
    "Si tienes una pregunta o algo que contarme, llámame: Arby.",
)


class AmbientAudio:
    """Play local effects synchronously from the runtime's audio worker."""

    def __init__(self, *, ffplay=None, audio_driver=None, audio_device=None,
                 player_context=None, playback_volume=100):
        self.ffplay = ffplay or "ffplay"
        self.audio_driver = audio_driver
        self.audio_device = audio_device
        self.player_context = player_context
        self.playback_volume = playback_volume

    def play(self, kind, cancel):
        filenames = {"whistle": "silbido.wav", "hum": "tarareo.wav",
                     "conversation_end": "cierre_gota.wav"}
        clip = CLIP_DIRECTORY / filenames[kind]
        if not clip.is_file():
            raise FileNotFoundError(clip)
        if cancel.is_set():
            return
        if callable(self.player_context):
            env, options = self.player_context()
        else:
            env, options = os.environ.copy(), {}
            if os.name == "nt":
                options["creationflags"] = subprocess.CREATE_NO_WINDOW
        if self.audio_driver:
            env["SDL_AUDIODRIVER"] = self.audio_driver
        if self.audio_device:
            env["AUDIODEV"] = self.audio_device
            if self.audio_driver == "pulseaudio":
                env["PULSE_SINK"] = self.audio_device
        volume = self.playback_volume
        if kind == "conversation_end":
            volume = round(volume * max(0.0, min(1.0, CONVERSATION_END_VOLUME)))
        command = [self.ffplay, "-hide_banner", "-loglevel", "error", "-nodisp", "-autoexit",
                   "-volume", str(volume), "-af", "aformat=sample_rates=48000:channel_layouts=stereo", str(clip)]
        deadline = time.monotonic() + 10
        with subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, **options) as player:
            try:
                while not cancel.is_set():
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"El efecto {clip.name} tardó demasiado.")
                    try:
                        _, diagnostic = player.communicate(timeout=0.05)
                    except subprocess.TimeoutExpired:
                        continue
                    if player.returncode or diagnostic.strip():
                        message = diagnostic.decode(errors="replace").strip()
                        raise RuntimeError(message or f"ffplay terminó con código {player.returncode}.")
                    return
            finally:
                if player.poll() is None:
                    player.kill()
                    player.communicate()


class AmbientSequence:
    """Schedule phrases after inactivity and gestures in event mode."""

    def __init__(self, settings: AmbientSettings, *, speak=True, rng=None, phrases=None,
                 office_phrases=None):
        self.settings = settings
        self._rng = rng if rng is not None else Random()
        if settings.mode == "oficina":
            catalog = OFFICE_PHRASES if office_phrases is None else tuple(office_phrases)
        else:
            catalog = (*EVENT_PHRASES, *(action.text for action in INVITATIONS)) if phrases is None else tuple(phrases)
        self._phrases = catalog if speak and settings.phrases_enabled else ()
        self._gesture_at = None
        self._phrase_at = None
        self._future = None
        self._playing_phrase = False
        self._retry_at = 0.0
        self._gesture_index = 0
        self._phrase_index = 0

    def tick(self, now: float, *, visitor_active: bool,
             submit: Callable[[AmbientAction], Future | None]):
        """Run at most one action, with no backlog of missed phrases."""
        if visitor_active:
            self._gesture_at = self._phrase_at = None
            return

        if self._future is not None:
            if not self._future.done():
                return
            if self._playing_phrase:
                if not self._future.cancelled() and self._future.exception() is None:
                    self._phrase_index = (self._phrase_index + 1) % len(self._phrases)
                self._phrase_at = None
            elif self._gesture_at is not None:
                self._gesture_at = max(self._gesture_at, now + 10)
            self._future = None

        if self._phrases and self._phrase_at is None:
            self._phrase_at = now + self._rng.uniform(*self.settings.invitation_range)
        if self.settings.mode == "evento" and self._gesture_at is None:
            self._gesture_at = now + self._rng.uniform(*self.settings.gesture_range)
        if now < self._retry_at:
            return

        phrase_due = self._phrase_at is not None and now >= self._phrase_at
        if phrase_due:
            action = AmbientAction("phrase", "alegres", self._phrases[self._phrase_index])
        elif self._gesture_at is not None and now >= self._gesture_at:
            action = GESTURES[self._gesture_index]
        else:
            return

        pending = submit(action)
        if pending is None:
            self._retry_at = now + 0.5
            return
        self._future = pending
        self._playing_phrase = phrase_due
        if not phrase_due:
            self._gesture_index = (self._gesture_index + 1) % len(GESTURES)
            self._gesture_at = now + self._rng.uniform(*self.settings.gesture_range)


def main():
    parser = argparse.ArgumentParser(description="Configura el modo y los intervalos de Arby.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("mode", choices=(*MODES, "ver"))
    parser.add_argument("--gestos", nargs=2, type=float, metavar=("MIN", "MAX"))
    parser.add_argument("--invitaciones", nargs=2, type=float, metavar=("MIN", "MAX"))
    args = parser.parse_args()
    if args.mode == "ver" and (args.gestos or args.invitaciones):
        parser.error("Los intervalos se cambian seleccionando oficina o evento.")
    try:
        settings = load_ambient_settings(args.db)
        if args.mode != "ver":
            settings = AmbientSettings(
                args.mode, *(args.gestos or settings.gesture_range),
                *(args.invitaciones or settings.invitation_range), settings.phrases_enabled,
            )
            save_ambient_settings(settings, args.db)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"No se pudo leer o guardar la configuración de Arby. {exc}\n")
    print(f"Modo {settings.mode} | gestos {settings.gesture_min_seconds:g}–"
          f"{settings.gesture_max_seconds:g} s | invitaciones "
          f"{settings.invitation_min_seconds:g}–{settings.invitation_max_seconds:g} s")


if __name__ == "__main__":
    main()
