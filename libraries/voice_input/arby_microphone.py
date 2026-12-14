"""Bridge microphone recognition to the shared conversation runtime."""
import logging
import random
import socket
import threading
import time

from libraries.audio.arby_recordings import EVENT_GREETINGS, PROXIMITY_GREETINGS, REPEAT_PHRASES
from libraries.core.arby_config import PROXIMITY_ENTER_SECONDS, PROXIMITY_EXIT_SECONDS


class MicrophoneInput:
    def __init__(self, runtime, config, stop, input_done, *, event_mode=False, greetings=None):
        # Optional audio dependencies are only imported in voice mode.
        from libraries.voice_input.arby_google_vad_iir import ArbyPipeline
        self.runtime = runtime
        self.stop = stop
        self.input_done = input_done
        self.resume_at = 0.0
        self.error = None
        self.proximity_sensor = getattr(config, "proximity_sensor", False)
        self.enter_seconds = getattr(config, "proximity_enter_seconds", PROXIMITY_ENTER_SECONDS)
        self.exit_seconds = getattr(config, "proximity_exit_seconds", PROXIMITY_EXIT_SECONDS)
        self.udp_socket = None
        self.udp_thread = None
        self.sensor_peer = None
        self.closing = False
        self.event_mode = event_mode
        self.greeting_catalog = tuple(greetings) if event_mode and greetings else None
        self._greetings = []
        self._last_greeting = None
        self._repeat_index = 0
        self.track_visits = getattr(runtime, "visit_recorder", None) is not None
        self.pipeline = ArbyPipeline(config, on_question=self.submit,
                                     on_unrecognized=self.request_repetition,
                                     is_paused=self.is_paused,
                                     on_voice_start=self.voice_started,
                                     on_conversation_start=self.conversation_started,
                                     on_conversation_end=self.conversation_ended,
                                     on_conversation_cancel=self.conversation_cancelled)
        self.pipeline.google_worker.debug = getattr(runtime, "debug", None)
        self.thread = threading.Thread(target=self.run, name="arby-microphone", daemon=True)

    def notify_sensor(self, active):
        if not self.proximity_sensor or self.udp_socket is None or self.sensor_peer is None:
            return
        try:
            self.udp_socket.sendto(b'1' if active else b'0', (self.sensor_peer, 5006))
        except OSError:
            logging.getLogger(__name__).warning('No se pudo enviar el estado al sensor', exc_info=True)

    def conversation_started(self):
        self.notify_sensor(True)
        if self.track_visits:
            self.runtime.visit_event('start')
        if self.proximity_sensor or self.event_mode:
            if not self._greetings:
                self._greetings = list(self.greeting_catalog or (EVENT_GREETINGS if self.event_mode else PROXIMITY_GREETINGS))
                random.shuffle(self._greetings)
                if self._greetings[-1] == self._last_greeting:
                    self._greetings[-1], self._greetings[0] = self._greetings[0], self._greetings[-1]
            greeting = self._greetings[-1]
            invitation = self.runtime.submit_fixed_phrase(greeting, state='alegres')
            self._last_greeting = self._greetings.pop()
            return invitation

    def conversation_ended(self, *, reset=False):
        self.notify_sensor(False)
        if self.closing:
            return
        # Queue the notification and session cleanup behind any current reply.
        self.runtime.end_voice_conversation(reset=reset or self.proximity_sensor)

    def trace(self, message, **details):
        debug = getattr(self.runtime, 'debug', None)
        if not debug:
            logging.getLogger(__name__).info("%s %s", message, details or "")
        if debug:
            debug.event('microfono', message, **details)

    def conversation_cancelled(self):
        self.conversation_ended(reset=True)

    def voice_started(self):
        self.trace('Inicio de voz detectado')
        self.runtime.interrupt_ambient()

    def is_paused(self):
        if self.runtime.capture_blocked:
            # Also discard the tail of speaker audio after playback ends.
            self.resume_at = time.monotonic() + 0.35
            return True
        return self.stop.is_set() or time.monotonic() < self.resume_at

    def try_submit_ambient(self, action):
        return self.pipeline.when_idle(lambda: self.runtime.try_submit_ambient(action))

    def submit(self, text):
        # The pipeline already excludes playback before delivering recognized text.
        # A queued visit-start reset must not discard its accompanying question.
        if self.track_visits or not self.is_paused():
            self.trace("Reconocimiento completado", characters=len(text))
            return (self.runtime.submit_voice_text(text) if self.track_visits
                    else self.runtime.submit_text(text))

    def request_repetition(self):
        self.trace("Voz no reconocida; solicitando repetición")
        if self.is_paused():
            return None
        phrase = REPEAT_PHRASES[self._repeat_index]
        pending = self.runtime.submit_fixed_phrase(phrase, state="duda")
        if pending is not None:
            self._repeat_index = (self._repeat_index + 1) % len(REPEAT_PHRASES)
        return pending

    def start(self):
        if self.proximity_sensor:
            self.udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                self.udp_socket.bind(("0.0.0.0", 5005))
                self.udp_socket.settimeout(0.2)
            except Exception:
                logging.getLogger(__name__).exception("No se pudo iniciar sensor de proximidad UDP en 0.0.0.0:5005")
                self.udp_socket.close()
                self.udp_socket = None
                raise
            self.trace("Escuchando sensor de proximidad UDP", address="0.0.0.0", port=5005)
            self.udp_thread = threading.Thread(target=self.listen_sensor, name="arby-proximity-sensor", daemon=True)
            self.udp_thread.start()
        self.thread.start()
        return self

    def listen_sensor(self):
        reported = confirmed = False
        changed_at = time.monotonic()
        try:
            while not self.stop.is_set() and not self.pipeline.stop_event.is_set():
                try:
                    payload, sender = self.udp_socket.recvfrom(1024)
                except socket.timeout:
                    payload = None
                now = time.monotonic()
                if payload is not None:
                    value = payload.strip()
                    self.trace(
                        "Paquete UDP recibido del sensor",
                        sender=sender[0], source_port=sender[1], port=5005,
                        payload=repr(payload), payload_hex=payload.hex(),
                        reported=reported, confirmed=confirmed,
                        state_seconds=round(now - changed_at, 3),
                    )
                    if value in (b"0", b"1", b"\x00", b"\x01"):
                        self.sensor_peer = sender[0]
                        nearby = value in (b"1", b"\x01")
                        if nearby != reported:
                            reported, changed_at = nearby, now
                    else:
                        self.trace("Paquete UDP ignorado: se esperaba 1 o 0", bytes=len(payload), sender=sender[0])

                # The last reported level remains in effect until the sensor sends a change.
                delay = self.enter_seconds if reported else self.exit_seconds
                if reported == confirmed or now - changed_at < delay:
                    continue
                if reported:
                    self.pipeline.google_worker.activate_proximity()
                    self.trace("Presencia confirmada por UDP", port=5005, sender=self.sensor_peer)
                else:
                    self.pipeline.google_worker.close_conversation()
                    self.trace("Ausencia confirmada por UDP", port=5005, sender=self.sensor_peer)
                confirmed = reported
        except OSError as exc:
            if not self.stop.is_set() and not self.pipeline.stop_event.is_set():
                logging.getLogger(__name__).exception("Falló el receptor UDP")
                self.error = exc
                self.runtime.events.put(("error", f"Sensor de proximidad UDP: {exc}"))
                self.stop.set()

    def run(self):
        try:
            self.pipeline.run()
        except Exception as exc:
            logging.getLogger(__name__).exception("Falló la entrada de micrófono")
            self.error = exc
            self.trace("Entrada de audio fallida", error=type(exc).__name__)
            self.runtime.events.put(("error", f"Micrófono: {type(exc).__name__}: {exc}"))
            self.stop.set()
        finally:
            self.input_done.set()

    def close(self):
        self.closing = True
        self.pipeline.close()
        if self.udp_thread is not None:
            self.udp_thread.join(timeout=1.0)
        if self.udp_socket is not None:
            self.pipeline.google_worker.close_conversation()
            self.notify_sensor(False)
            self.udp_socket.close()
        if self.thread.ident is not None:
            self.thread.join(timeout=2.0)
