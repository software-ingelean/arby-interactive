"""Genera cierres suaves reproducibles, sin dependencias ni servicios externos."""
from pathlib import Path
import math
import struct
import wave

RATE = 48000
TARGET_PEAK_DBFS = -1.0
DESTINATION = Path(__file__).resolve().parents[1] / 'assets' / 'ambient'


def synthesize(notes, duration):
    samples = []
    for index in range(round(duration * RATE)):
        at = index / RATE
        value = 0.0
        for start, frequency, length, gain in notes:
            elapsed = at - start
            if 0 <= elapsed < length:
                # Smooth attack/release and a warm, nearly pure tone.
                attack = min(1.0, elapsed / 0.035)
                release = min(1.0, (length - elapsed) / 0.14)
                envelope = attack * attack * release * release * math.exp(-3 * elapsed / length)
                value += gain * envelope * (
                    math.sin(2 * math.pi * frequency * elapsed)
                    + 0.12 * math.sin(2 * math.pi * frequency * 2 * elapsed)
                )
        samples.append(round(max(-1, min(1, value)) * 32767))
    return samples


def main():
    options = {
        'cierre_suave.wav': ([(0, 659.25, 0.48, 0.13), (0.22, 523.25, 0.58, 0.13)], 0.85),
        'cierre_campanita.wav': ([(0, 783.99, 0.72, 0.12), (0, 1175.99, 0.55, 0.025)], 0.8),
        'cierre_gota.wav': ([(0, 523.25, 0.36, 0.14)], 0.44),
    }
    DESTINATION.mkdir(parents=True, exist_ok=True)
    for name, (notes, duration) in options.items():
        samples = synthesize(notes, duration)
        # Leave headroom and set playback loudness separately in arby_ambient.py.
        target = round(32767 * 10 ** (TARGET_PEAK_DBFS / 20))
        scale = target / max(abs(sample) for sample in samples)
        samples = [round(sample * scale) for sample in samples]
        with wave.open(str(DESTINATION / name), 'wb') as output:
            output.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
            output.writeframes(struct.pack(f'<{len(samples)}h', *samples))
        peak = max(abs(sample) for sample in samples) / 32768
        print(f'{name}: {duration:.2f} s; pico {20 * math.log10(peak):.1f} dBFS')


if __name__ == '__main__':
    main()
