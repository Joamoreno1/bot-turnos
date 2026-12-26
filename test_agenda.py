from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from agenda import admite, leer_horario, sugerir_adelantos, turnos_de, turnos_libres
from calendario import Evento
from pacientes import Ficha, leer_disponibilidad

ZONA = ZoneInfo("America/Argentina/Cordoba")
AHORA = datetime(2026, 12, 21, 10, 0, tzinfo=ZONA)  # lunes
HORARIO = leer_horario(
    {"lunes": "09:00-12:00, 15:00-17:00 online", "martes": "09:00-12:00,15:00-17:00",
     "miércoles": "9-16 presencial", "jueves": ""},
    50, 60,
)


def evento(titulo, dia, desde, minutos=50):
    inicio = datetime(2026, 12, dia, *desde, tzinfo=ZONA)
    return Evento(titulo + str(dia), titulo, inicio, inicio + timedelta(minutes=minutos))


def ficha(nombre, flexibilidad="normal", disponibilidad="", modalidad="presencial", zona=ZONA, whatsapp=""):
    return Ficha(nombre, modalidad, zona, "individual", "semanal",
                 leer_disponibilidad(disponibilidad), flexibilidad, whatsapp)


EVENTOS = [
    evento("Turno: Juan Pérez", 22, (10, 0)),
    evento("Turno: Juana Gómez", 22, (15, 30), 30),
    evento("juan perez", 29, (10, 0)),
]


def horas(desde, hasta, momento=None, ficha=None):
    libres = turnos_libres(EVENTOS, date(2026, 12, desde), date(2026, 12, hasta), momento,
                           HORARIO, AHORA, ficha=ficha)
    return [f"{t:%d %H}" for t in libres]


def test_lee_horario_por_dia():
    assert HORARIO.modalidad == {0: "online", 1: "ambas", 2: "presencial", 3: "ambas"}
    assert HORARIO.franjas[3] == ()


def test_salta_lo_ocupado():
    assert horas(22, 22) == ["22 09", "22 11", "22 16"]


def test_no_ofrece_horas_pasadas():
    assert horas(21, 21) == ["21 11", "21 15", "21 16"]


def test_cada_dia_tiene_su_horario():
    assert horas(23, 24, "tarde") == ["23 13", "23 14", "23 15"]


def test_filtra_por_la_ficha():
    assert horas(22, 23, ficha=ficha("Ana", disponibilidad="miércoles 9-11")) == ["23 09", "23 10"]


def test_presencial_no_va_a_un_dia_online():
    inicio = datetime(2026, 12, 28, 9, tzinfo=ZONA)
    assert admite(ficha("Ana"), inicio, inicio + timedelta(minutes=50), HORARIO, ZONA) == \
        "es presencial y ese día atendés online"


def test_respeta_la_hora_del_extranjero():
    sofia = ficha("Sofía", modalidad="online", zona=ZoneInfo("Europe/Madrid"))
    temprano = datetime(2026, 12, 28, 9, tzinfo=ZONA)
    tarde = datetime(2026, 12, 28, 17, tzinfo=ZONA)
    assert admite(sofia, temprano, temprano + timedelta(minutes=50), HORARIO, ZONA) is None
    assert admite(sofia, tarde, tarde + timedelta(minutes=50), HORARIO, ZONA) == "allá serían las 21:00"


def test_busca_por_palabra_completa_y_sin_tildes():
    assert [e.inicio.day for e in turnos_de("Juan Perez", EVENTOS, None, ZONA)] == [22, 29]
    assert [e.inicio.day for e in turnos_de("Juan", EVENTOS, date(2026, 12, 29), ZONA)] == [29]


# Miércoles 23: se cancela el turno de las 11 y quedan estos.
MIERCOLES = [
    evento("Turno: Ana Gómez", 23, (9, 0)),
    evento("Turno: Luis", 23, (10, 0)),
    evento("Turno: Pedro Ruiz", 23, (13, 0)),
    evento("Turno: Marta Sosa", 23, (14, 0)),
    evento("Turno: Laura Paz", 23, (15, 0)),
]
HUECO = datetime(2026, 12, 23, 11, tzinfo=ZONA)


def test_adelanta_al_ultimo_para_terminar_antes():
    fichas = [ficha("Laura Paz", "confianza")]
    sugerencias, _ = sugerir_adelantos(MIERCOLES, HUECO, fichas, HORARIO, AHORA)
    assert [(s.evento.titulo, s.ahorro) for s in sugerencias] == [("Turno: Laura Paz", timedelta(hours=1))]


def test_descarta_fijos_y_los_que_no_pueden():
    fichas = [ficha("Laura Paz", "comodin", disponibilidad="miércoles 14-16")]
    sugerencias, descartados = sugerir_adelantos(MIERCOLES, HUECO, fichas, HORARIO, AHORA)
    assert sugerencias == []
    assert [(e.titulo, motivo) for e, _, motivo in descartados] == [("Turno: Laura Paz", "no puede en ese horario")]

    fichas = [ficha("Laura Paz", "fijo")]
    _, descartados = sugerir_adelantos(MIERCOLES, HUECO, fichas, HORARIO, AHORA)
    assert descartados[0][2] == "tiene horario fijo"


def test_una_pareja_no_entra_en_un_hueco_chico():
    pareja = evento("Turno: Lucía y Martín", 23, (14, 30), 90)
    dia = [MIERCOLES[0], MIERCOLES[1], evento("Turno: Otro", 23, (12, 0)), pareja]
    sugerencias, _ = sugerir_adelantos(dia, HUECO, [], HORARIO, AHORA)
    assert sugerencias == []
