from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from agenda import (
    admite,
    fichas_del_turno,
    leer_horario,
    sugerir_adelantos,
    turnos_de,
    turnos_libres,
    un_turno_por_persona,
)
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
    assert [e.inicio.day for e in turnos_de("Juan Perez", EVENTOS, None, ZONA).lista] == [22, 29]
    assert [e.inicio.day for e in turnos_de("Juan", EVENTOS, date(2026, 12, 29), ZONA).lista] == [29]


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
    sugerencias, _, _ = sugerir_adelantos(MIERCOLES, HUECO, fichas, HORARIO, AHORA)
    assert [(s.evento.titulo, s.ahorro) for s in sugerencias] == [("Turno: Laura Paz", timedelta(hours=1))]


def test_descarta_fijos_y_los_que_no_pueden():
    fichas = [ficha("Laura Paz", "comodin", disponibilidad="miércoles 14-16")]
    sugerencias, descartados, _ = sugerir_adelantos(MIERCOLES, HUECO, fichas, HORARIO, AHORA)
    assert sugerencias == []
    assert [(e.titulo, motivo) for e, _, motivo in descartados] == [("Turno: Laura Paz", "no puede en ese horario")]

    fichas = [ficha("Laura Paz", "fijo")]
    _, descartados, _ = sugerir_adelantos(MIERCOLES, HUECO, fichas, HORARIO, AHORA)
    assert descartados[0][2] == "tiene horario fijo"


def test_una_pareja_no_entra_en_un_hueco_chico():
    pareja = evento("Turno: Lucía y Martín", 23, (14, 30), 90)
    dia = [MIERCOLES[0], MIERCOLES[1], evento("Turno: Otro", 23, (12, 0)), pareja]
    sugerencias, _, _ = sugerir_adelantos(dia, HUECO, [], HORARIO, AHORA)
    assert sugerencias == []


def test_reconoce_al_fijo_aunque_el_turno_diga_solo_el_nombre():
    dia = [*MIERCOLES[:4], evento("Ana", 23, (15, 0))]
    sugerencias, descartados, dudosos = sugerir_adelantos(
        dia, HUECO, [ficha("Ana Gómez", "fijo")], HORARIO, AHORA)
    assert (sugerencias, dudosos) == ([], [])
    assert [(f.nombre, motivo) for _, f, motivo in descartados] == [("Ana Gómez", "tiene horario fijo")]


def test_si_el_turno_puede_ser_de_dos_no_sugiere_hasta_que_ella_elija():
    ana = evento("Ana", 23, (15, 0))
    dia = [*MIERCOLES[1:4], ana]
    gomez, ruiz = ficha("Ana Gómez", "fijo"), ficha("Ana Ruiz", "comodin")
    sugerencias, descartados, dudosos = sugerir_adelantos(dia, HUECO, [gomez, ruiz], HORARIO, AHORA)
    assert (sugerencias, descartados, dudosos) == ([], [], [(ana, [gomez, ruiz])])

    sugerencias, _, _ = sugerir_adelantos(dia, HUECO, [gomez, ruiz], HORARIO, AHORA, {ana.id: ruiz})
    assert [s.ficha for s in sugerencias] == [ruiz]
    _, descartados, _ = sugerir_adelantos(dia, HUECO, [gomez, ruiz], HORARIO, AHORA, {ana.id: gomez})
    assert descartados == [(ana, gomez, "tiene horario fijo")]


def test_un_turno_por_persona():
    turnos = [evento("Turno: Ana", 22, (9, 0)), evento("ana", 23, (9, 0)), evento("Ana Paz", 23, (10, 0))]
    assert un_turno_por_persona(turnos, []) == [turnos[0], turnos[2]]
    # Con dos Anas en las fichas, cada turno "Ana" puede ser de cualquiera.
    assert un_turno_por_persona(turnos, [ficha("Ana Gómez"), ficha("Ana Ruiz")]) == turnos


def test_lo_que_ella_dijo_aclara_de_quien_es_el_turno():
    fichas = [ficha("Ana Gómez"), ficha("Ana Ruiz")]
    assert fichas_del_turno("Turno: Ana", fichas, "Ana").lista == fichas
    assert fichas_del_turno("Turno: Ana", fichas, "Ana Ruiz").lista == [fichas[1]]
