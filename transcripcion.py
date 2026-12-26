"""Audio a texto con Whisper, corriendo en esta computadora."""

from functools import lru_cache

from faster_whisper import WhisperModel


@lru_cache(maxsize=1)
def _modelo(tamanio: str) -> WhisperModel:
    # La primera vez descarga el modelo; después queda guardado.
    return WhisperModel(tamanio, device="cpu", compute_type="int8")


def transcribir(ruta: str, tamanio: str = "small") -> str:
    segmentos, _ = _modelo(tamanio).transcribe(ruta, language="es", vad_filter=True)
    return " ".join(s.text.strip() for s in segmentos)
