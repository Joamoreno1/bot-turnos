"""Compara nombres que pueden estar mal transcriptos o incompletos.

El audio no distingue «Jiménez» de «Giménez», y en el calendario a veces dice solo «Ana».
Acá se buscan los candidatos; si hay más de uno, elige siempre la profesional.
"""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from interprete import RELLENO, _normalizar

# Palabras de un título que no son parte del nombre: "Turno: Ana (online)".
NO_ES_NOMBRE = RELLENO | {"online", "virtual", "presencial", "videollamada", "zoom", "meet", "pareja"}
PARECIDO_MINIMO = 0.8  # De 0 a 1. «Laura» y «Lara» dan 0,89; «Gómez» y «López», 0,6.
LETRAS_MINIMAS = 4  # En nombres más cortos, una letra distinta ya es otro nombre.

# Letras que suenan igual, en orden. La C mayúscula es la «ch».
SONIDOS = [
    ("ch(?=r)", "k"), ("ch", "C"), ("ph", "f"), ("h", ""),
    ("g(?=[ei])", "j"), ("gu(?=[ei])", "g"), ("^x", "j"),
    ("qu", "k"), ("c(?=[eiy])", "s"), ("c", "k"), ("z", "s"),
    ("v", "b"), ("n(?=b)", "m"), ("ll", "i"), ("y", "i"),
    (r"(.)\1+", r"\1"),
]


@dataclass(frozen=True)
class Coincidencias:
    lista: list
    seguras: bool = True  # False: solo se parecen o les falta una parte, hay que preguntar.


def palabras(texto: str) -> frozenset[str]:
    """Las palabras del nombre, en minúsculas, sin tildes y sin "Turno", "de", "online"..."""
    todas = frozenset(re.findall(r"\w+", _normalizar(texto)))
    return todas - NO_ES_NOMBRE or todas


def sonido(palabra: str) -> str:
    """Cómo suena: "gimenez" y "jimenez" dan "jimenes"."""
    for letras, suena in SONIDOS:
        palabra = re.sub(letras, suena, palabra)
    return palabra


def suenan_igual(a: str, b: str) -> bool:
    if min(len(a), len(b)) == 1:  # Una inicial: "Ana G."
        return a[0] == b[0]
    return sonido(a) == sonido(b)


def se_parecen(a: str, b: str) -> bool:
    if suenan_igual(a, b):
        return True
    a, b = sonido(a), sonido(b)
    return min(len(a), len(b)) >= LETRAS_MINIMAS and SequenceMatcher(None, a, b).ratio() >= PARECIDO_MINIMO


def _incluye(completo, parte, comparar) -> bool:
    """Si cada palabra de `parte` está en `completo`."""
    return bool(parte) and all(any(comparar(p, c) for c in completo) for p in parte)


def buscar(dicho: str, candidatos, nombre) -> Coincidencias:
    """Los candidatos que pueden ser la persona que se nombró. `nombre(c)` da el nombre de cada uno."""
    dichas = palabras(dicho)
    pares = [(c, palabras(nombre(c))) for c in candidatos]
    seguras = [c for c, p in pares if _incluye(p, dichas, suenan_igual)]
    if seguras:
        return Coincidencias(seguras)
    return Coincidencias([
        c for c, p in pares
        if _incluye(p, dichas, se_parecen) or _incluye(dichas, p, se_parecen)
    ], seguras=False)


def fichas_del_titulo(titulo: str, fichas) -> Coincidencias:
    """De quién puede ser un turno del calendario, según su título."""
    escritas = palabras(titulo)
    pares = [(f, palabras(f.nombre)) for f in fichas]
    iguales = [f for f, p in pares if p == escritas]
    if iguales:
        return Coincidencias(iguales)
    # El título tiene el nombre entero de la ficha, y quizás algo más. Si dice "Ana Gómez
    # primera vez" y hay fichas de "Ana" y de "Ana Gómez", vale la más completa.
    enteras = [(f, p) for f, p in pares if _incluye(escritas, p, suenan_igual)]
    enteras = [f for f, p in enteras if not any(p < otra for _, otra in enteras)]
    # El título tiene solo una parte: "Ana" puede ser "Ana Gómez".
    parciales = [f for f, p in pares if _incluye(p, escritas, suenan_igual) and f not in enteras]
    if enteras or parciales:
        return Coincidencias(enteras + parciales)
    return Coincidencias([
        f for f, p in pares
        if _incluye(escritas, p, se_parecen) or _incluye(p, escritas, se_parecen)
    ], seguras=False)
