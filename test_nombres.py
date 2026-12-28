from types import SimpleNamespace

import pytest

from nombres import buscar, fichas_del_titulo, palabras, se_parecen, suenan_igual


def nombrar(dicho, *nombres):
    r = buscar(dicho, nombres, str)
    return r.lista, r.seguras


def del_titulo(titulo, *nombres):
    r = fichas_del_titulo(titulo, [SimpleNamespace(nombre=n) for n in nombres])
    return [f.nombre for f in r.lista], r.seguras


@pytest.mark.parametrize("a, b", [
    ("jimenez", "gimenez"), ("gonzalez", "gonzales"), ("vanesa", "banessa"), ("ximena", "jimena"),
    ("matias", "mathias"), ("dayana", "daiana"), ("sofia", "sophia"), ("ana", "anna"),
    ("cristina", "christina"), ("quique", "kike"),
])
def test_suenan_igual(a, b):
    assert suenan_igual(a, b)


@pytest.mark.parametrize("a, b", [
    ("ana", "eva"), ("gomez", "lopez"), ("luis", "lucia"), ("pedro", "pablo"), ("juan", "ivan"),
    ("marta", "marcos"), ("diego", "diana"),
])
def test_nombres_distintos(a, b):
    assert not se_parecen(a, b)


def test_el_titulo_no_siempre_es_solo_el_nombre():
    assert palabras("Turno: Ana Gómez (online)") == {"ana", "gomez"}
    assert palabras("Turno") == {"turno"}


def test_buscar():
    assert nombrar("Jiménez", "Turno: Laura Giménez", "Turno: Ana Paz") == (["Turno: Laura Giménez"], True)
    # Suenan igual: el audio no alcanza para saber cuál es.
    assert nombrar("Ana Jiménez", "Ana Giménez", "Ana Jiménez") == (["Ana Giménez", "Ana Jiménez"], True)
    assert nombrar("Ana", "Ana Gómez", "Juana Paz", "Ana Ruiz") == (["Ana Gómez", "Ana Ruiz"], True)
    # Si está Juan, no hace falta ofrecer a Juana; si no está, se ofrece como duda.
    assert nombrar("Juan", "Juan Pérez", "Juana Paz") == (["Juan Pérez"], True)
    assert nombrar("Juan", "Juana Paz", "Pedro Ruiz") == (["Juana Paz"], False)
    # En el calendario falta el apellido.
    assert nombrar("Ana Gómez", "Turno: Ana", "Turno: Luis", "") == (["Turno: Ana"], False)
    assert nombrar("Ana Gómez", "Ana Ruiz") == ([], False)


def test_de_quien_es_un_titulo():
    assert del_titulo("Turno: Ana", "Ana Gómez", "Luis Paz") == (["Ana Gómez"], True)
    assert del_titulo("Ana G.", "Ana Gómez", "Ana Ruiz") == (["Ana Gómez"], True)
    assert del_titulo("Ana", "Ana Gómez", "Ana Ruiz") == (["Ana Gómez", "Ana Ruiz"], True)
    assert del_titulo("Laura Jiménez", "Laura Giménez") == (["Laura Giménez"], True)
    # Escrito igual gana.
    assert del_titulo("Laura Jiménez", "Laura Giménez", "Laura Jiménez") == (["Laura Jiménez"], True)
    assert del_titulo("Lucía y Martín Paz", "Lucía", "Lucía y Martín Paz") == (["Lucía y Martín Paz"], True)
    assert del_titulo("Ana Gómez primera vez", "Ana", "Ana Gómez") == (["Ana Gómez"], True)
    # Solo se parecen: hay que preguntar.
    assert del_titulo("Juan Paz", "Juana Paz") == (["Juana Paz"], False)
    assert del_titulo("Supervisión", "Ana Gómez") == ([], False)
    assert del_titulo("", "Ana Gómez") == ([], False)
