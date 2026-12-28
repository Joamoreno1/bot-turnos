"""Convierte un pedido en español ("pasame a Juan al jueves a las 4") en datos.

Reconoce cinco acciones: agendar, mover, cancelar, consultar los huecos libres y
consultar los turnos ya agendados.

Usa reglas y no un modelo de lenguaje: es gratis, predecible, fácil de testear
y los nombres de los pacientes no salen de la computadora.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta


class PedidoIncompleto(ValueError):
    """Falta un dato o no se entiende. El mensaje se le muestra a la usuaria."""


@dataclass(frozen=True)
class Pedido:
    accion: str  # "agendar", "mover", "cancelar", "libres" o "turnos"
    paciente: str | None
    inicio: datetime | None  # None: no dijo la hora, hay que ofrecerle huecos.
    desde: date  # Días en los que buscar huecos o turnos, ambos incluidos.
    hasta: date
    momento: str | None = None  # "manana", "tarde" o "noche"
    origen: date | None = None  # "el turno DEL MARTES": qué día es el que se mueve.
    # Si hoy es martes, "el martes" puede ser hoy o dentro de 7 días. Cuando hay esa duda,
    # `origen` (o `desde`, en una consulta) es hoy y acá va la otra posibilidad.
    otra_fecha: date | None = None


DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}
_PALABRAS = (
    "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece "
    "catorce quince dieciseis diecisiete dieciocho diecinueve veinte veintiuno "
    "veintidos veintitres veinticuatro veinticinco veintiseis veintisiete "
    "veintiocho veintinueve treinta"
).split()
NUMEROS = {palabra: n for n, palabra in enumerate(_PALABRAS)}
NUMEROS.update({"una": 1, "primero": 1, "treinta y uno": 31, "cuarenta": 40, "cincuenta": 50})

# De más larga a más corta, para que "treinta y uno" gane sobre "treinta".
_NUM = r"(?:\d{1,2}|" + "|".join(sorted(NUMEROS, key=len, reverse=True)) + r")"

RE_HORA = re.compile(
    rf"\ba\s+las?\s+(?P<h>{_NUM})\b"
    rf"(?:\s*[:.]\s*(?P<mm>\d{{2}})\b"
    rf"|\s+y\s+(?P<mas>media|cuarto|{_NUM})\b"
    rf"|\s+menos\s+(?P<menos>cuarto|{_NUM})\b)?"
    r"(?:\s*(?:hs|horas|h)\b\.?)?"
    r"(?:\s*(?:(?:de|a|por|en)\s+la\s+(?P<momento>manana|tarde|noche)\b"
    r"|(?P<ampm>[ap])\.?\s?m\b\.?))?"
)
RE_HORA_SUELTA = re.compile(
    r"\b(?P<h>\d{1,2})(?::(?P<mm>\d{2})\b(?:\s*(?:hs|h)\b\.?)?|\s*(?:hs|horas)\b\.?)"
)
RE_MEDIODIA = re.compile(r"\bal\s+mediodia\b")
RE_MOMENTO = re.compile(r"\b(?:a|por|en|de)\s+la\s+(?P<momento>manana|tarde|noche)\b")

RE_DIA_MES = re.compile(rf"\b(?P<d>{_NUM})\s+de\s+(?P<m>{'|'.join(MESES)})\b")
RE_BARRAS = re.compile(r"\b(?P<d>\d{1,2})/(?P<m>\d{1,2})\b")
RE_EL_DIA = re.compile(rf"\b[ea]l\s+(?:dia\s+)?(?:(?:{'|'.join(DIAS)})\s+)?(?P<d>{_NUM})\b")
# "antes" y "despues" guardan si aclaró que es el próximo: "el próximo martes", "el martes que viene".
RE_SEMANA = re.compile(
    rf"\b(?:el\s+)?(?P<antes>proximo\s+)?(?P<dia>{'|'.join(DIAS)})\b"
    r"(?P<despues>\s+(?:que\s+viene|proximo)\b)?"
)
RE_RELATIVO = re.compile(r"\b(?P<rel>pasado\s+manana|manana|hoy)\b")

RE_MOVER = re.compile(
    r"\b(?:reagend\w*|reprogram\w*|pasa(?:me|lo|la|melo|mela|r|rlo|rla)?"
    r"|mov(?:e|eme|elo|ela|er|erlo|erla)|cambia(?:me|lo|la|r|rle|le)?|corre(?:me|lo|la|r)?)\b"
)
RE_CANCELAR = re.compile(
    r"\b(?:cancel\w*|suspend\w*|no\s+(?:viene|vino|va\s+a\s+(?:venir|poder)|puede\s+(?:venir|ir)))\b"
)
RE_LIBRES = re.compile(
    r"\b(?:libres?|huecos?|disponib\w*|espacios?|lugar(?:es)?|que\s+horarios?|cuando\s+puedo)\b"
)
# Preguntas por lo ya agendado. Solo al principio de la frase, para no confundirlas con
# "anotame a Juan el jueves que viene" o "tengo que anotar a Ana".
RE_TURNOS = re.compile(
    r"^\W*(?:(?:hola|buenas|buen\s+dia|bueno|che|y|a\s+ver|por\s+favor|decime|mostrame|contame"
    r"|quiero\s+(?:ver|saber))\b\W*)*"
    r"(?:(?:que|cuales\s+son|cuantos|cuantas)\s+(?:(?:mis|los|las)\s+)?"
    r"(?:turnos?|pacientes?|sesion(?:es)?|citas?|consultas?)"
    r"|(?:que|(?:a\s+)?quien(?:es)?)\s+(?:tengo|hay|atiendo|me\s+toca)"
    r"|quien(?:es)?\s+vienen?"
    r"|(?:mis|los)\s+(?:turnos|pacientes)"
    r"|mi\s+agenda"
    r"|tengo\s+(?:algun\s+)?(?:turnos?|pacientes?|algo|a\s+alguien))\b"
)
RE_ORIGEN = re.compile(
    rf"\bdel?\s+(?P<antes>proximo\s+)?(?P<dia>{'|'.join(DIAS)}|pasado\s+manana|manana|hoy)\b"
    r"(?P<despues>\s+(?:que\s+viene|proximo)\b)?"
    rf"(?:\s+a\s+las?\s+{_NUM}\b(?:\s+y\s+(?:media|cuarto)\b|:\d{{2}})?)?"
)
RE_SEMANA_PROXIMA = re.compile(
    r"\b(?:de\s+|en\s+|para\s+)?la\s+(?:semana\s+(?:que\s+viene|proxima)|(?:proxima|otra)\s+semana)\b"
)
RE_ESTA_SEMANA = re.compile(r"\besta\s+semana\b")

# Lo que viene después de estas palabras es una explicación, no el nombre.
CORTES = {"que", "porque", "pero", "si", "cuando", "no"}

# Palabras que se descartan solo en los bordes: "María del Carmen" queda entero.
RELLENO = set(
    "hola bueno che por favor gracias anotame anota anotar agendame agenda agendar "
    "poneme pone ponele poner reservame reserva reservar dame dale haceme necesito quiero "
    "que me le este turno turnos sesion cita consulta un una a al para con el la los de del en y "
    "paciente nuevo nueva dia es eh ok otro otra horario hora sacame podes podrias".split()
)


def _normalizar(texto: str) -> str:
    """Minúsculas y sin tildes, conservando la posición de cada letra."""
    return "".join(
        unicodedata.normalize("NFD", c)[0].lower() for c in texto
    )


def _numero(texto: str) -> int:
    return int(texto) if texto.isdigit() else NUMEROS[texto]


def _tapar(texto: str, tramo: tuple[int, int]) -> str:
    """Reemplaza por '|' lo ya interpretado, sin mover el resto."""
    inicio, fin = tramo
    return texto[:inicio] + "|" * (fin - inicio) + texto[fin:]


def _buscar_hora(norm: str) -> tuple[tuple[int, int] | None, str | None, str]:
    """Devuelve (hora y minutos, momento del día, texto restante)."""
    if m := RE_MEDIODIA.search(norm):
        return (12, 0), None, _tapar(norm, m.span())

    m = RE_HORA.search(norm) or RE_HORA_SUELTA.search(norm)
    if not m:
        if m := RE_MOMENTO.search(norm):
            return None, m["momento"], _tapar(norm, m.span())
        return None, None, norm
    g = m.groupdict()
    norm = _tapar(norm, m.span())

    hora, minutos = _numero(g["h"]), 0
    if g.get("mm"):
        minutos = int(g["mm"])
    elif g.get("mas"):
        minutos = {"media": 30, "cuarto": 15}.get(g["mas"]) or _numero(g["mas"])

    momento = g.get("momento")
    if not momento and (otro := RE_MOMENTO.search(norm)):  # "el martes a la tarde, a las 4"
        momento = otro["momento"]
        norm = _tapar(norm, otro.span())

    if hora > 23 or minutos > 59:
        raise PedidoIncompleto("No entendí la hora. ¿Me la repetís?")

    if momento in ("tarde", "noche") or g.get("ampm") == "p":
        if hora < 12:
            hora += 12
        elif hora == 12 and momento == "noche":
            raise PedidoIncompleto("¿Las 12 del mediodía o de la noche? Decime «al mediodía».")
    elif momento == "manana" or g.get("ampm") == "a":
        if g.get("ampm") == "a" and hora == 12:
            hora = 0
    elif 1 <= hora <= 7 and not (g["h"].startswith("0")):
        hora += 12  # Sin aclarar, "a las 4" en un consultorio es a la tarde.

    if g.get("menos"):
        resta = 15 if g["menos"] == "cuarto" else _numero(g["menos"])
        total = hora * 60 - resta
        hora, minutos = divmod(total % (24 * 60), 60)
    return (hora, minutos), momento, norm


def _fecha(anio: int, mes: int, dia: int) -> date:
    try:
        return date(anio, mes, dia)
    except ValueError:
        raise PedidoIncompleto(f"El {dia}/{mes} no existe. ¿Me repetís la fecha?") from None


def _buscar_fecha(norm: str, hoy: date) -> tuple[date | None, str]:
    semana = RE_SEMANA.search(norm)
    m = RE_DIA_MES.search(norm) or RE_BARRAS.search(norm)
    fecha = None

    if m:
        dia = _numero(m["d"])
        mes = MESES.get(m["m"]) or int(m["m"])
        fecha = _fecha(hoy.year, mes, dia)
        if fecha < hoy:
            fecha = _fecha(hoy.year + 1, mes, dia)
    elif m := RE_EL_DIA.search(norm):
        dia = _numero(m["d"])
        fecha = _fecha(hoy.year, hoy.month, dia) if dia >= hoy.day else None
        if fecha is None:
            anio, mes = (hoy.year + 1, 1) if hoy.month == 12 else (hoy.year, hoy.month + 1)
            fecha = _fecha(anio, mes, dia)

    if fecha:
        norm = _tapar(norm, m.span())
        if semana:
            if DIAS.index(semana["dia"]) != fecha.weekday():
                raise PedidoIncompleto(
                    f"El {fecha:%d/%m} no cae {semana['dia']}. ¿Cuál es la fecha correcta?"
                )
            norm = _tapar(norm, semana.span())
        return fecha, norm

    if m := RE_RELATIVO.search(norm):
        dias = {"hoy": 0, "manana": 1}.get(m["rel"], 2)
        return hoy + timedelta(days=dias), _tapar(norm, m.span())

    if semana:
        # Siempre la próxima vez que caiga ese día; si hoy es martes, "el martes" es en 7.
        faltan = (DIAS.index(semana["dia"]) - hoy.weekday()) % 7 or 7
        return hoy + timedelta(days=faltan), _tapar(norm, semana.span())

    return None, norm


def _aclara_proximo(m: re.Match) -> bool:
    """¿Dijo "el próximo martes" o "el martes que viene"?"""
    return bool(m["antes"] or m["despues"])


def _puede_ser_hoy(norm: str, hoy: date) -> bool:
    """¿Nombró el día de la semana de hoy, sin aclarar si es hoy o el próximo?"""
    m = RE_SEMANA.search(norm)
    if not m or DIAS.index(m["dia"]) != hoy.weekday() or _aclara_proximo(m):
        return False
    # "El martes 29", "hoy martes" o "el martes de la semana que viene" no dejan dudas.
    aclaraciones = (RE_DIA_MES, RE_BARRAS, RE_EL_DIA, RE_RELATIVO, RE_SEMANA_PROXIMA)
    return not any(r.search(norm) for r in aclaraciones)


def _buscar_rango(norm: str, hoy: date) -> tuple[tuple[date, date] | None, str]:
    """Días pedidos: uno solo ("el martes") o una semana."""
    lunes = hoy - timedelta(days=hoy.weekday())
    if m := RE_SEMANA_PROXIMA.search(norm):
        norm = _tapar(norm, m.span())
        lunes += timedelta(days=7)
        if dia := RE_SEMANA.search(norm):  # "el martes de la semana que viene"
            fecha = lunes + timedelta(days=DIAS.index(dia["dia"]))
            return (fecha, fecha), _tapar(norm, dia.span())
        return (lunes, lunes + timedelta(days=6)), norm
    if m := RE_ESTA_SEMANA.search(norm):
        return (hoy, lunes + timedelta(days=6)), _tapar(norm, m.span())
    fecha, norm = _buscar_fecha(norm, hoy)
    return ((fecha, fecha) if fecha else None), norm


def _buscar_origen(norm: str, hoy: date) -> tuple[date | None, date | None, str]:
    """Devuelve (día del turno a mover, otra fecha posible si hay duda, texto restante)."""
    m = RE_ORIGEN.search(norm)
    if not m:
        return None, None, norm
    otra = None
    if m["dia"] in DIAS:
        faltan = (DIAS.index(m["dia"]) - hoy.weekday()) % 7
        if faltan == 0 and _aclara_proximo(m):
            faltan = 7
        elif faltan == 0:
            otra = hoy + timedelta(days=7)
        fecha = hoy + timedelta(days=faltan)
    else:
        fecha = hoy + timedelta(days={"hoy": 0, "manana": 1}.get(m["dia"], 2))
    return fecha, otra, _tapar(norm, m.span())


def _buscar_paciente(original: str, norm: str) -> str:
    for tramo in re.finditer(r"[^|,.;:!?¡¿\n]+", norm):
        palabras = [
            (p.group(), original[tramo.start() + p.start(): tramo.start() + p.end()])
            for p in re.finditer(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", tramo.group())
        ]
        while palabras and palabras[0][0] in RELLENO:
            palabras.pop(0)
        corte = next((i for i, (n, _) in enumerate(palabras) if n in CORTES), len(palabras))
        palabras = palabras[:corte]
        while palabras and palabras[-1][0] in RELLENO:
            palabras.pop()
        if palabras:
            return " ".join(o[0].upper() + o[1:] if len(n) > 3 or i == 0 else o
                            for i, (n, o) in enumerate(palabras))
    raise PedidoIncompleto("Me falta el nombre del paciente.")


def _paciente_con_mayuscula(original: str, norm: str) -> str | None:
    """Para consultas de huecos: solo toma un nombre si está claro que lo es."""
    m = re.search(r"\b(?:a|para|con)\s+(?=[^|\s])", norm)
    while m:
        nombre = re.match(r"[A-ZÁÉÍÓÚÑÜ][\w'-]+(?:\s+[A-ZÁÉÍÓÚÑÜ][\w'-]+)*", original[m.end():])
        if nombre and "|" not in norm[m.end(): m.end() + nombre.end()]:
            return nombre.group()
        m = re.compile(r"\b(?:a|para|con)\s+(?=[^|\s])").search(norm, m.end())
    return None


def interpretar(texto: str, ahora: datetime) -> Pedido:
    """Devuelve el pedido o lanza PedidoIncompleto. `ahora` lleva zona horaria."""
    original = unicodedata.normalize("NFC", texto)
    norm = _normalizar(original)
    hoy = ahora.date()

    accion, origen, otra_fecha = "agendar", None, None
    if m := RE_MOVER.search(norm):
        accion = "mover"
        norm = _tapar(norm, m.span())
        origen, otra_fecha, norm = _buscar_origen(norm, hoy)
    elif m := RE_CANCELAR.search(norm):
        accion = "cancelar"
        norm = _tapar(norm, m.span())
    elif RE_LIBRES.search(norm):
        accion = "libres"
    elif RE_TURNOS.search(norm):
        accion = "turnos"

    hora, momento, norm = _buscar_hora(norm)
    puede_ser_hoy = accion in ("cancelar", "turnos") and _puede_ser_hoy(norm, hoy)
    rango, norm = _buscar_rango(norm, hoy)
    if puede_ser_hoy and rango:
        # _buscar_rango eligió el de la semana próxima: queda como segunda opción.
        otra_fecha, rango = rango[0], (hoy, hoy)
    un_dia = rango is not None and rango[0] == rango[1]

    if accion == "cancelar":
        # El día y la hora dicen cuál turno se cancela, no adónde va.
        paciente = _buscar_paciente(original, norm)
        if (rango and not un_dia) or (hora and not rango):
            raise PedidoIncompleto("Decime qué día es el turno. Por ejemplo: «el martes».")
        origen = rango[0] if rango else None
        inicio = datetime.combine(origen, time(*hora), tzinfo=ahora.tzinfo) if hora else None
        return Pedido("cancelar", paciente, inicio, hoy, hoy, None, origen, otra_fecha)

    if accion == "turnos":  # Se muestra el día completo, aunque diga una hora.
        desde, hasta = rango or (hoy, hoy + timedelta(days=7))
        return Pedido("turnos", None, None, desde, hasta, momento, None, otra_fecha)

    if accion == "libres":
        paciente = _paciente_con_mayuscula(original, norm)
        hora = None  # Se muestran todos los huecos del día.
    else:
        paciente = _buscar_paciente(original, norm)
        if (hora and not un_dia) or (accion == "agendar" and not rango):
            raise PedidoIncompleto(
                "Me falta el día. Por ejemplo: «el martes» o «el 23 de diciembre»."
            )

    inicio = None
    if hora:
        inicio = datetime.combine(rango[0], time(*hora), tzinfo=ahora.tzinfo)
        if inicio <= ahora:
            raise PedidoIncompleto(f"Las {inicio:%H:%M} del {inicio:%d/%m} ya pasaron.")

    desde, hasta = rango or (hoy, hoy + timedelta(days=7))
    return Pedido(accion, paciente, inicio, desde, hasta, momento, origen, otra_fecha)
