"""Reglas de la agenda: huecos libres, qué turno es de quién y a quién conviene adelantar.

No habla con Google ni con Telegram, así se puede testear con datos inventados.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from interprete import DIAS, _normalizar

MODALIDADES = {"online", "presencial"}
# Para pacientes en otro huso horario: no proponer nada fuera de esta franja, en su hora.
HORA_RAZONABLE = (time(8), time(21))
# Un comodín se acomoda donde sea, pero solo si se le avisa con esta anticipación.
AVISO_COMODIN = timedelta(hours=24)
ORDEN_FLEXIBILIDAD = {"comodin": 0, "confianza": 1, "normal": 2}


@dataclass(frozen=True)
class Horario:
    franjas: dict  # día (0 es lunes) -> ((abre, cierra), ...)
    modalidad: dict  # día -> "online", "presencial" o "ambas"
    duracion: timedelta
    cada: timedelta  # Cada cuánto puede empezar un turno.


@dataclass(frozen=True)
class Sugerencia:
    evento: object
    ficha: object  # None si el paciente no tiene ficha
    inicio: datetime  # Adónde se movería
    ahorro: timedelta  # Cuánto antes terminaría el día


def hora(texto: str) -> time:
    """'9', '9:30' o '09:00'."""
    h, _, m = texto.strip().partition(":")
    return time(int(h), int(m or 0))


def franja(texto: str) -> tuple[time, time]:
    """'9-12' o '09:00-12:30'."""
    desde, hasta = texto.split("-")
    abre, cierra = hora(desde), hora(hasta)
    if abre >= cierra:
        raise ValueError(f"la franja {texto} termina antes de empezar")
    return abre, cierra


def leer_horario(por_dia: dict[str, str], duracion: int, cada: int) -> Horario:
    """Arma el horario desde el .env: {"lunes": "09:00-12:00 online", "sabado": "", ...}."""
    if cada <= 0 or duracion <= 0:
        raise ValueError("La duración y la frecuencia de los turnos deben ser mayores a cero.")
    franjas, modalidad = {}, {}
    for nombre, texto in por_dia.items():
        dia = DIAS.index(_normalizar(nombre.strip()))
        partes = texto.replace(",", " ").split()
        modalidad[dia] = _normalizar(partes.pop()) if partes and _normalizar(partes[-1]) in MODALIDADES else "ambas"
        franjas[dia] = tuple(franja(p) for p in partes)
    return Horario(franjas, modalidad, timedelta(minutes=duracion), timedelta(minutes=cada))


def se_pisa(inicio: datetime, fin: datetime, eventos, ignorar: str | None = None) -> bool:
    return any(e.inicio < fin and inicio < e.fin for e in eventos if e.id != ignorar)


def dentro_del_horario(inicio: datetime, fin: datetime, horario: Horario, zona) -> bool:
    i, f = inicio.astimezone(zona), fin.astimezone(zona)
    return i.date() == f.date() and any(
        abre <= i.time() and f.time() <= cierra for abre, cierra in horario.franjas.get(i.weekday(), ())
    )


def admite(ficha, inicio: datetime, fin: datetime, horario: Horario, zona) -> str | None:
    """Por qué ese horario no le sirve al paciente, o None si le sirve."""
    if ficha is None:
        return None
    if ficha.modalidad == "presencial" and horario.modalidad.get(inicio.astimezone(zona).weekday()) == "online":
        return "es presencial y ese día atendés online"
    # La disponibilidad está en la hora del paciente.
    i, f = inicio.astimezone(ficha.zona), fin.astimezone(ficha.zona)
    if ficha.disponibilidad and not any(
        (dia is None or dia == i.weekday()) and (abre is None or (abre <= i.time() and f.time() <= cierra))
        for dia, abre, cierra in ficha.disponibilidad
    ):
        return "no puede en ese horario"
    otro_huso = i.utcoffset() != inicio.astimezone(zona).utcoffset()
    if otro_huso and not (HORA_RAZONABLE[0] <= i.time() and f.time() <= HORA_RAZONABLE[1]):
        return f"allá serían las {i:%H:%M}"
    return None


def _en_momento(h: int, momento: str | None) -> bool:
    return {None: True, "manana": h < 13, "tarde": 13 <= h < 20, "noche": h >= 19}[momento]


def turnos_libres(
    eventos, desde: date, hasta: date, momento: str | None, horario: Horario, ahora: datetime,
    duracion: timedelta | None = None, ficha=None,
) -> list[datetime]:
    """Horarios libres; con ficha, solo los que le sirven a ese paciente."""
    duracion = duracion or horario.duracion
    zona = ahora.tzinfo
    libres, dia = [], desde
    while dia <= hasta:
        for abre, cierra in horario.franjas.get(dia.weekday(), ()):
            inicio = datetime.combine(dia, abre, tzinfo=zona)
            fin = datetime.combine(dia, cierra, tzinfo=zona)
            while inicio + duracion <= fin:
                if (inicio > ahora and _en_momento(inicio.hour, momento)
                        and not se_pisa(inicio, inicio + duracion, eventos)
                        and admite(ficha, inicio, inicio + duracion, horario, zona) is None):
                    libres.append(inicio)
                inicio += horario.cada
        dia += timedelta(days=1)
    return libres


def _palabras(texto: str) -> set[str]:
    return set(re.findall(r"\w+", _normalizar(texto)))


def turnos_de(paciente: str, eventos, origen: date | None, zona) -> list:
    """Turnos cuyo título contiene todas las palabras del nombre."""
    buscadas = _palabras(paciente)
    return [
        e for e in eventos
        if buscadas <= _palabras(e.titulo)
        and (origen is None or e.inicio.astimezone(zona).date() == origen)
    ]


def turnos_del_dia(eventos, dia: date, momento: str | None, zona) -> list:
    """Lo agendado ese día y, si se pidió, solo a la mañana, a la tarde o a la noche."""
    return [
        e for e in eventos
        if e.inicio.astimezone(zona).date() == dia
        and _en_momento(e.inicio.astimezone(zona).hour, momento)
    ]


def ficha_del_turno(titulo: str, fichas):
    """La ficha cuyo nombre completo aparece en el título del evento."""
    palabras = _palabras(titulo)
    candidatas = [f for f in fichas if _palabras(f.nombre) <= palabras]
    return max(candidatas, key=lambda f: len(_palabras(f.nombre)), default=None)


def ficha_por_nombre(nombre: str, fichas):
    """La única ficha que contiene lo que se dijo ("Ana" encuentra a "Ana Gómez")."""
    buscadas = _palabras(nombre)
    candidatas = [f for f in fichas if buscadas <= _palabras(f.nombre)]
    return candidatas[0] if len(candidatas) == 1 else None


def sugerir_adelantos(eventos, hueco: datetime, fichas, horario: Horario, ahora: datetime):
    """A quién de más tarde conviene pasar al hueco para terminar el día antes.

    Devuelve las sugerencias, de la que más adelanta la salida a la que menos, y los
    descartados como (evento, ficha, motivo).
    """
    zona = ahora.tzinfo
    del_dia = [e for e in eventos if e.inicio.astimezone(zona).date() == hueco.astimezone(zona).date()]
    if not del_dia or hueco <= ahora:
        return [], []
    termina = max(e.fin for e in del_dia)
    sugerencias, descartados = [], []
    for e in del_dia:
        if e.inicio <= hueco:
            continue
        nuevo_fin = hueco + (e.fin - e.inicio)
        resto = [o for o in del_dia if o.id != e.id]
        ahorro = termina - max([nuevo_fin, *(o.fin for o in resto)])
        if (ahorro <= timedelta(0) or se_pisa(hueco, nuevo_fin, resto)
                or not dentro_del_horario(hueco, nuevo_fin, horario, zona)):
            continue  # Moverlo no la deja irse antes, o no entra.
        ficha = ficha_del_turno(e.titulo, fichas)
        motivo = "tiene horario fijo" if ficha and ficha.flexibilidad == "fijo" else admite(
            ficha, hueco, nuevo_fin, horario, zona
        )
        if motivo:
            descartados.append((e, ficha, motivo))
        else:
            sugerencias.append(Sugerencia(e, ficha, hueco, ahorro))
    sugerencias.sort(key=lambda s: (-s.ahorro, flexibilidad(s.ficha, s.inicio, ahora)))
    return sugerencias, descartados


def flexibilidad(ficha, inicio: datetime, ahora: datetime) -> int:
    """Cuánto cuesta pedirle el cambio: 0 es lo más fácil. Sin ficha va al final."""
    if ficha is None:
        return 3
    if ficha.flexibilidad == "comodin" and inicio - ahora < AVISO_COMODIN:
        return ORDEN_FLEXIBILIDAD["normal"]
    return ORDEN_FLEXIBILIDAD.get(ficha.flexibilidad, 2)
