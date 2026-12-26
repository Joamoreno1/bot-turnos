"""Fichas de pacientes: un archivo CSV que se edita con Excel, Numbers o VS Code."""

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from agenda import franja
from interprete import DIAS, _normalizar

COLUMNAS = ["nombre", "modalidad", "zona_horaria", "tipo", "frecuencia",
            "disponibilidad", "flexibilidad", "whatsapp"]
# Valores válidos; el primero es el que se usa si la celda está vacía.
VALORES = {
    "modalidad": ["presencial", "online"],
    "tipo": ["individual", "pareja"],
    "frecuencia": ["semanal", "quincenal", "otra"],
    "flexibilidad": ["normal", "comodin", "confianza", "fijo"],
}


class FichaInvalida(ValueError):
    """La planilla tiene un error. El mensaje dice fila y columna."""


@dataclass(frozen=True)
class Ficha:
    nombre: str
    modalidad: str
    zona: ZoneInfo
    tipo: str
    frecuencia: str
    disponibilidad: tuple  # ((día o None, desde o None, hasta o None), ...); vacía = siempre
    flexibilidad: str
    whatsapp: str  # Solo números, con código de país: 5493511234567


def leer_disponibilidad(texto: str) -> tuple:
    """"miércoles / jueves 9-12 / todos 18-20" -> ((2, None, None), (3, 9:00, 12:00), (None, 18:00, 20:00))."""
    resultado = []
    for parte in texto.split("/"):
        palabras = _normalizar(parte).split()
        if not palabras:
            continue
        dia = None
        if palabras[0] in DIAS:
            dia = DIAS.index(palabras.pop(0))
        elif palabras[0] in ("todos", "cualquiera"):
            palabras.pop(0)
        if len(palabras) > 1:
            raise ValueError(f"no entiendo «{parte.strip()}»; escribilo como «lunes 9-12»")
        abre, cierra = franja(palabras[0]) if palabras else (None, None)
        resultado.append((dia, abre, cierra))
    return tuple(resultado)


def _valor(fila: dict, columna: str) -> str:
    valor = _normalizar(fila.get(columna, "")) or VALORES[columna][0]
    if valor not in VALORES[columna]:
        raise ValueError(f"{columna} «{fila[columna]}» no vale; usá {', '.join(VALORES[columna])}")
    return valor


def _ficha(fila: dict, zona_local: ZoneInfo) -> Ficha:
    try:
        zona = ZoneInfo(fila.get("zona_horaria") or zona_local.key)
    except (KeyError, ValueError):
        raise ValueError(f"zona_horaria «{fila['zona_horaria']}» no existe; ej.: Europe/Madrid") from None
    return Ficha(
        nombre=fila["nombre"],
        modalidad=_valor(fila, "modalidad"),
        zona=zona,
        tipo=_valor(fila, "tipo"),
        frecuencia=_valor(fila, "frecuencia"),
        disponibilidad=leer_disponibilidad(fila.get("disponibilidad", "")),
        flexibilidad=_valor(fila, "flexibilidad"),
        whatsapp=re.sub(r"\D", "", fila.get("whatsapp", "")),
    )


def cargar(ruta: Path, zona_local: ZoneInfo) -> list[Ficha]:
    """Lee la planilla. Si no existe, el bot sigue andando sin fichas."""
    if not ruta.exists():
        return []
    try:
        lineas = ruta.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeDecodeError:
        raise FichaInvalida("Guardá la planilla como «CSV UTF-8».") from None
    if not lineas:
        return []
    # Excel en español separa con punto y coma; Numbers y VS Code, con coma.
    separador = ";" if lineas[0].count(";") > lineas[0].count(",") else ","
    lector = csv.DictReader(lineas, delimiter=separador)
    faltan = [c for c in COLUMNAS if c not in {_normalizar(x.strip()) for x in lector.fieldnames or []}]
    if faltan:
        raise FichaInvalida(f"A la planilla le faltan las columnas: {', '.join(faltan)}.")
    fichas = []
    for numero, crudo in enumerate(lector, start=2):
        fila = {_normalizar(k.strip()): (v or "").strip() for k, v in crudo.items() if k}
        if not fila.get("nombre"):
            continue
        fila["nombre"] = crudo[next(k for k in crudo if k and _normalizar(k.strip()) == "nombre")].strip()
        try:
            fichas.append(_ficha(fila, zona_local))
        except ValueError as error:
            raise FichaInvalida(f"Fila {numero} ({fila['nombre']}): {error}.") from None
    return fichas
