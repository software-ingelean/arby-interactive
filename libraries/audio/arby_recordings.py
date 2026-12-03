"""Catálogo de frases y generación de grabaciones con la voz de Arby."""
from __future__ import annotations

import asyncio
from hashlib import sha256
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from libraries.core.arby_response import clean_for_speech


RECORDINGS_DIR = Path(__file__).resolve().parents[2] / "assets" / "phrases"

PROXIMITY_GREETINGS = (
    "¡Hola! Soy Arby. Cuéntame, ¿qué tienes en mente?",
    "¡Buenas! Qué gusto verte. ¿Charlamos un ratito?",
    "¡Hola! Soy el Árbol de la Felicidad. ¿Qué te hace sonreír hoy?",
    "¡Hola! Bienvenido a mi rinconcito. ¿De qué te gustaría hablar?",
    "¡Buenas! Aquí Arby. Cuéntame cómo va tu día.",
    "¡Hola, qué alegría tenerte por aquí! ¿Me cuentas algo de ti?",
    "¡Hola! Quédate un momentico y cuéntame qué te trae por aquí.",
    "¡Hola! Soy Arby. ¿Tienes alguna pregunta para este árbol?",
    "¡Buenas! ¿Hacemos una pausa para conversar?",
    "¡Hola! Justo tenía ganas de charlar. ¿Por dónde empezamos?",
    "¡Hola! Qué bueno que llegaste. Cuéntame qué estás pensando.",
    "¡Buenas! Soy Arby. Dime, ¿qué te gustaría descubrir hoy?",
    "¡Hola! Si traes una duda, soy todo oídos. ¿Qué quieres preguntar?",
    "¡Hola! Qué gusto saludarte. ¿Me cuentas algo bueno que te pasó hoy?",
    "¡Buenas! Te habla Arby. ¿Qué tema te da curiosidad?",
    "¡Hola! Este árbol tiene tiempo para escucharte. ¿Qué me cuentas?",
    "¡Hola! Si te apetece una charla, yo pongo la sombra. ¿De qué hablamos?",
    "¡Buenas! ¿Qué tal va todo? Cuéntame, te escucho.",
    "¡Hola! Soy Arby. Podemos empezar con una pregunta o con un cuento. ¿Qué prefieres?",
    "¡Hola! Qué gusto que hayas hecho una parada por aquí. ¿Qué te gustaría contarme?",
    "¡Buenas! ¿Te animas a contarme algo curioso que hayas aprendido?",
    "¡Hola! Entre tantas ramas siempre hay espacio para una buena conversación. ¿Empezamos?",
    "¡Hola! Soy Arby. Si pudieras preguntarle cualquier cosa a un árbol, ¿qué sería?",
    "¡Buenas! Pasa y saluda. ¿Cómo te ha tratado el día?",
    "¡Hola! Tengo ganas de conocerte. ¿Qué disfrutas hacer cuando tienes tiempo libre?",
    "¡Hola! Soy Arby. ¿Quieres que te cuente algo o prefieres contarme tú?",
    "¡Buenas! Qué gusto encontrarnos. ¿Hay algo que quieras conversar conmigo?",
    "¡Hola! Llegaste justo a tiempo para una charla. ¿Cuál es tu tema favorito?",
    "¡Hola! Aquí está Arby. ¿Qué te gustaría que exploráramos en esta conversación?",
    "¡Buenas! Las mejores conversaciones empiezan con un saludo. ¿Qué me dices tú?",
    "¡Hola! Si tienes ganas de hablar, aquí estoy. ¿Cómo te sientes hoy?",
    "¡Hola! Qué alegría que te acercaras. Cuéntame qué te gustaría hacer hoy.",
    "¡Buenas! Soy Arby, tu vecino de hojas verdes. ¿Qué novedad me traes?",
    "¡Hola! ¿Quieres que charlemos de algo que te apasione? Te escucho.",
    "¡Hola! Soy Arby. Dime una cosa que siempre hayas querido saber.",
    "¡Buenas! Gracias por pasar a saludar. ¿Qué historia te gustaría contarme?",
)

REPEAT_QUESTION = "Perdón, no te escuché bien. ¿Me lo repites?"
REPEAT_PHRASES = (
    REPEAT_QUESTION,
    "¿Me lo repites, porfa?",
    "Uy, se me escapó lo que dijiste.",
    "No alcancé a entenderte. ¿Puedes repetirlo?",
    "Dímelo otra vez, porfa. Te escucho.",
    "Un momentico, ¿qué me decías?",
    "Solo escuché una parte. ¿Me lo repites?",
    "Esa se me pasó. ¿Me la dices otra vez?",
    "¿Puedes decirlo un poquito más despacio?",
    "Se me perdió el hilo. ¿Me lo repites?",
)
SOUND_TEST = "Hola, soy Arby. Esta es una prueba de sonido."
BOT_ERROR = "Se me enredaron un poquito las ramas."
BOT_TRY_LATER = "¿Me lo repites en un momento?"
IDENTITY_CLARIFY = "Gracias por aclararlo. ¿Cómo prefieres que te llame?"
IDENTITY_CHOOSE = "¿Cuál de los nombres que te mencioné es el tuyo?"

EVENT_GREETINGS = (
    "¡Bienvenido a Toco Madera! Soy Arby. Esta experiencia es posible gracias a Toco Madera y a mis creadores, INGE-LEAN y Arbilito Frutal. ¿Te ayudo a elegir algo de la carta?",
    "¡Hola! Soy Arby. Te doy la bienvenida a Toco Madera. Gracias a este establecimiento y a mis creadores, INGE-LEAN y Arbilito Frutal, podemos charlar aquí. ¿Qué se te antoja del menú?",
    "¡Hola! Soy Arby. Qué alegría recibirte en Toco Madera. Estoy aquí gracias a este establecimiento y a mis creadores, INGE-LEAN y Arbilito Frutal. ¿Miramos la carta juntos?",
)

EVENT_PHRASES = (
    "¡Bienvenidos a Toco Madera! Los napolitanos están entre los recomendados de la carta: huevos en salsa napolitana, queso de búfala, parmesano, pan crocante y pesto.",
    "¿Antojo de algo dulce? La torta de naranja amapola es uno de los recomendados de Toco Madera.",
    "Gracias a Toco Madera y a mis creadores, INGE-LEAN y Arbilito Frutal, hoy podemos compartir esta experiencia.",
    "Si te gusta la costilla de cerdo, mira el sándwich recomendado de Toco Madera: viene en focaccia, con ensalada cremosa de repollo y zanahoria, papas crocantes y salsa de la casa.",
    "Entre los cafés fríos de Toco Madera, el maracuyá coffee está marcado como recomendado. ¿Te provoca conocerlo?",
    "Para más información sobre el menú, la disponibilidad o tus preferencias alimentarias, consulta al personal de Toco Madera.",
    "Para quienes buscan un bowl, Toco Madera recomienda el de pollo: pollo rebozado, pasta penne con queso pepperjack y ensalada con tomate cherry y zucchini encurtido.",
    "Los huevos al gusto también son un recomendado de Toco Madera: omelette, revueltos o fritos, con pan de masa madre.",
    "¿Buscas un lugar para trabajar? En Toco Madera puedes usar las áreas comunes consumiendo algo del menú, sin un cobro adicional por el espacio.",
    "Si vienes con tu equipo, pregunta por la sala de juntas de Toco Madera. El personal te ayuda a confirmar las condiciones y reservar.",
    "Yo pongo la buena conversación y Toco Madera pone el lugar para compartirla. ¡Gracias por visitarnos!",
)


def speech_text(text):
    """Alias de pronunciación solo para audio; conserva los nombres en pantalla."""
    text = re.sub(r"\bINGE(?:[-–—\s]+)?LEAN\b", "injelín", text, flags=re.IGNORECASE)
    return re.sub(r"\bArby\b", "Árbi", text, flags=re.IGNORECASE)


def recording_path(config, text):
    profile = (config.voice, config.rate, config.pitch, config.volume)
    key = json.dumps((*profile, speech_text(text)), ensure_ascii=False).encode("utf-8")
    return RECORDINGS_DIR / f"{sha256(key).hexdigest()}.mp3"


def phrases_to_record():
    from libraries.core.arby_ambient import INVITATIONS
    from libraries.core.arby_touch import PHRASES

    phrases = (
        *PROXIMITY_GREETINGS, *EVENT_GREETINGS,
        *REPEAT_PHRASES, SOUND_TEST, BOT_ERROR, BOT_TRY_LATER,
        IDENTITY_CLARIFY, IDENTITY_CHOOSE,
        *EVENT_PHRASES,
        *(action.text for action in INVITATIONS),
        *(phrase for group in PHRASES.values() for phrase in group),
    )
    return tuple(dict.fromkeys(map(clean_for_speech, phrases)))


async def record_phrases(config):
    import edge_tts

    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    phrases = phrases_to_record()
    print(f"Voz: {config.voice} | velocidad: {config.rate} | tono: {config.pitch}", flush=True)
    for index, text in enumerate(phrases, 1):
        target = recording_path(config, text)
        if target.is_file() and 0 < target.stat().st_size <= config.max_prefetch_bytes:
            continue
        with NamedTemporaryFile(dir=RECORDINGS_DIR, suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
        try:
            print(f"[{index}/{len(phrases)}] {text}", flush=True)
            tts = edge_tts.Communicate(speech_text(text), config.voice, rate=config.rate,
                                       pitch=config.pitch, volume=config.volume)
            await asyncio.wait_for(tts.save(str(temporary)), config.timeout_seconds)
            if not 0 < temporary.stat().st_size <= config.max_prefetch_bytes:
                raise ValueError("El audio generado está vacío o excede el tamaño permitido.")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    print(f"{len(phrases)} frases disponibles para reproducción local.", flush=True)


def main():
    from libraries.audio.arby_tts import TTSConfig
    from libraries.core.arby_env import load_environment
    from run_arby import load_config

    load_environment()
    settings = load_config()
    profile = {key: getattr(settings, key) for key in ("voice", "rate", "pitch")
               if getattr(settings, key) is not None}
    asyncio.run(record_phrases(TTSConfig(**profile)))


if __name__ == "__main__":
    main()
