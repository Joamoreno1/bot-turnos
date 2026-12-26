from datetime import time
from zoneinfo import ZoneInfo

import pytest

from pacientes import FichaInvalida, cargar

ZONA = ZoneInfo("America/Argentina/Cordoba")
ENCABEZADO = "nombre;modalidad;zona_horaria;tipo;frecuencia;disponibilidad;flexibilidad;whatsapp\n"


def planilla(tmp_path, filas):
    ruta = tmp_path / "pacientes.csv"
    ruta.write_text(ENCABEZADO + filas, encoding="utf-8")
    return ruta


def test_lee_la_planilla_de_excel(tmp_path):
    ruta = planilla(tmp_path, "Sofía Díaz;Online;Europe/Madrid;individual;quincenal;lunes / martes 9-11;Comodín;+54 9 351 123-4567\n"
                              "Juan Pérez;;;;;;;\n")
    sofia, juan = cargar(ruta, ZONA)
    assert (sofia.nombre, sofia.modalidad, sofia.zona.key, sofia.flexibilidad, sofia.whatsapp) == (
        "Sofía Díaz", "online", "Europe/Madrid", "comodin", "5493511234567")
    assert sofia.disponibilidad == ((0, None, None), (1, time(9), time(11)))
    assert (juan.modalidad, juan.tipo, juan.flexibilidad, juan.disponibilidad) == ("presencial", "individual", "normal", ())


def test_sin_planilla_no_hay_fichas(tmp_path):
    assert cargar(tmp_path / "no-existe.csv", ZONA) == []


@pytest.mark.parametrize("fila, error", [
    ("Ana;remoto;;;;;;", "Fila 2 \\(Ana\\): modalidad"),
    ("Ana;;Marte/Base;;;;;", "zona_horaria"),
    ("Ana;;;;;lunes de 9 a 12;;", "no entiendo"),
])
def test_avisa_errores(tmp_path, fila, error):
    with pytest.raises(FichaInvalida, match=error):
        cargar(planilla(tmp_path, fila + "\n"), ZONA)
