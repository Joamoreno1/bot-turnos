from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from interprete import PedidoIncompleto, interpretar

# Lunes 21 de diciembre de 2026, 10:00
AHORA = datetime(2026, 12, 21, 10, 0, tzinfo=ZoneInfo("America/Argentina/Cordoba"))


@pytest.mark.parametrize("texto, paciente, esperado", [
    ("Anotame a Juan Pérez el martes a las 4 de la tarde", "Juan Pérez", "2026-12-22 16:00"),
    ("Anotame a Juan Pérez el martes a las cuatro.", "Juan Pérez", "2026-12-22 16:00"),
    ("Turno para María Gómez mañana a las 10 y media", "María Gómez", "2026-12-22 10:30"),
    ("Agendá a Lucía mañana a las 9 de la mañana", "Lucía", "2026-12-22 09:00"),
    ("Agendame a Lucía mañana a la mañana, a las 9", "Lucía", "2026-12-22 09:00"),
    ("pasado mañana a las 15:30 sofía", "Sofía", "2026-12-23 15:30"),
    ("Hola, poneme a María del Carmen Ruiz el jueves que viene a las cinco y cuarto, gracias",
     "María del Carmen Ruiz", "2026-12-24 17:15"),
    ("Pedro el 23 de diciembre a las 18 hs", "Pedro", "2026-12-23 18:00"),
    ("Pedro el veintitrés de diciembre a las 18 horas", "Pedro", "2026-12-23 18:00"),
    ("Pedro el miércoles 23 a las 11", "Pedro", "2026-12-23 11:00"),
    ("Pedro el miércoles 23 de diciembre a las 11", "Pedro", "2026-12-23 11:00"),
    ("Ana el 5 de enero a las 8 de la noche", "Ana", "2027-01-05 20:00"),
    ("Ana el 5 a las 11", "Ana", "2027-01-05 11:00"),
    ("Ana 5/1 a las 16.30", "Ana", "2027-01-05 16:30"),
    ("Ana hoy a las 5 menos cuarto", "Ana", "2026-12-21 16:45"),
    ("Ana el viernes a la una", "Ana", "2026-12-25 13:00"),
    ("Ana el viernes a la una menos diez", "Ana", "2026-12-25 12:50"),
    ("Ana el viernes al mediodía", "Ana", "2026-12-25 12:00"),
    ("Ana el lunes a las 10", "Ana", "2026-12-28 10:00"),
    ("Ana el viernes a las 4 p.m.", "Ana", "2026-12-25 16:00"),
    ("Un turno para el viernes a las 17 para Julián Díaz", "Julián Díaz", "2026-12-25 17:00"),
])
def test_entiende(texto, paciente, esperado):
    turno = interpretar(texto, AHORA)
    assert turno.accion == "agendar"
    assert (turno.paciente, f"{turno.inicio:%Y-%m-%d %H:%M}") == (paciente, esperado)


@pytest.mark.parametrize("texto, error", [
    ("Anotame a Juan a las 4", "día"),
    ("Anotame un turno el martes a las 4", "nombre"),
    ("Juan hoy a las 9 de la mañana", "pasaron"),
    ("Juan el 31 de febrero a las 10", "no existe"),
    ("Juan el martes 23 de diciembre a las 10", "no cae"),
    ("Juan el martes a las 27", "hora"),
])
def test_avisa(texto, error):
    with pytest.raises(PedidoIncompleto, match=error):
        interpretar(texto, AHORA)


@pytest.mark.parametrize("texto, accion, paciente, inicio, desde, hasta, momento, origen", [
    ("¿Qué huecos tengo el jueves a la tarde?", "libres", None, None, "12-24", "12-24", "tarde", None),
    ("Decime los horarios que me quedan libres esta semana", "libres", None, None, "12-21", "12-27", None, None),
    ("¿Qué turnos libres hay la semana que viene?", "libres", None, None, "12-28", "01-03", None, None),
    ("¿Cuándo puedo meter a Juan Pérez?", "libres", "Juan Pérez", None, "12-21", "12-28", None, None),
    ("Anotame a Juan el martes", "agendar", "Juan", None, "12-22", "12-22", None, None),
    ("Reagendame a Juan Pérez", "mover", "Juan Pérez", None, "12-21", "12-28", None, None),
    ("Reagendame a Juan Pérez que no puede venir", "mover", "Juan Pérez", None, "12-21", "12-28", None, None),
    ("Reprogramá a Ana para la semana que viene", "mover", "Ana", None, "12-28", "01-03", None, None),
    ("Pasá a Juan Pérez del martes al jueves a las 5", "mover", "Juan Pérez", "12-24 17:00", "12-24", "12-24", None, "12-22"),
    ("Pasame el turno de Ana del martes a las 4 para el jueves a las 5 y media", "mover", "Ana", "12-24 17:30", "12-24", "12-24", None, "12-22"),
    ("Movelo a Juan al miércoles 23 a la mañana", "mover", "Juan", None, "12-23", "12-23", "manana", None),
    ("Cambiame a Ana al martes de la semana que viene a las 11", "mover", "Ana", "12-29 11:00", "12-29", "12-29", None, None),
])
def test_acciones(texto, accion, paciente, inicio, desde, hasta, momento, origen):
    p = interpretar(texto, AHORA)
    assert (p.accion, p.paciente, p.inicio and f"{p.inicio:%m-%d %H:%M}", f"{p.desde:%m-%d}",
            f"{p.hasta:%m-%d}", p.momento, p.origen and f"{p.origen:%m-%d}") == (
        accion, paciente, inicio, desde, hasta, momento, origen)


@pytest.mark.parametrize("texto, paciente, origen, inicio", [
    ("Me canceló Juan Pérez el martes", "Juan Pérez", "12-22", None),
    ("Juan no viene el martes", "Juan", "12-22", None),
    ("Cancelá a Ana del jueves", "Ana", "12-24", None),
    ("Cancelame el turno de Ana del miércoles a las 10", "Ana", "12-23", "12-23 10:00"),
    ("Suspendé la sesión de Pedro de mañana", "Pedro", "12-22", None),
    ("Me canceló Sofía", "Sofía", None, None),
])
def test_cancelar(texto, paciente, origen, inicio):
    p = interpretar(texto, AHORA)
    assert (p.accion, p.paciente, p.origen and f"{p.origen:%m-%d}", p.inicio and f"{p.inicio:%m-%d %H:%M}") == (
        "cancelar", paciente, origen, inicio)
