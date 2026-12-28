"""Conversaciones completas, con un calendario de mentira y nombres inventados."""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import bot
from calendario import Evento

AHORA = datetime(2026, 12, 22, 10, 0, tzinfo=bot.ZONA)  # martes


def evento(titulo, dia, hora):
    inicio = datetime(2026, 12, dia, hora, tzinfo=bot.ZONA)
    return Evento(f"{titulo}-{dia}", f"Turno: {titulo}", inicio, inicio + timedelta(minutes=50))


class RelojFijo(datetime):
    @classmethod
    def now(cls, tz=None):
        return AHORA.astimezone(tz)


class Chat:
    """Manda textos y toca botones como lo haría ella."""

    def __init__(self):
        self.context = SimpleNamespace(user_data={})
        self.mensajes = []  # (texto, {nombre del botón: dato})

    async def _responder(self, texto, reply_markup=None):
        filas = reply_markup.inline_keyboard if reply_markup else []
        self.mensajes.append((texto, {b.text: b.callback_data for fila in filas for b in fila}))

    def decir(self, texto):
        update = SimpleNamespace(message=SimpleNamespace(reply_text=self._responder))
        asyncio.run(bot.proponer(update, self.context, texto))
        return self.mensajes[-1]

    def tocar(self, boton):
        consulta = SimpleNamespace(
            data=self.mensajes[-1][1][boton], answer=AsyncMock(), edit_message_text=AsyncMock(),
            message=SimpleNamespace(reply_text=self._responder, reply_markup=None),
        )
        update = SimpleNamespace(callback_query=consulta, effective_user=SimpleNamespace(id=1), message=None)
        asyncio.run(bot.responder_boton(update, self.context))
        return self.mensajes[-1]


@pytest.fixture
def agenda(monkeypatch, tmp_path):
    """Los turnos del calendario y la lista de los que se cancelaron."""
    datos = SimpleNamespace(turnos=[], cancelados=[])
    monkeypatch.setattr(bot, "datetime", RelojFijo)
    monkeypatch.setattr(bot, "AUTORIZADOS", {1})
    monkeypatch.setattr(bot, "PACIENTES", tmp_path / "no_existe.csv")
    monkeypatch.setattr(bot.calendario, "eventos", lambda _, desde, hasta: [
        e for e in datos.turnos if e.fin > desde and e.inicio < hasta])
    monkeypatch.setattr(bot.calendario, "cancelar_turno", lambda _, e: datos.cancelados.append(e.id))
    return datos


def test_pregunta_cual_turno_y_despues_pide_confirmar(agenda):
    agenda.turnos = [evento("Juan", 22, 16), evento("Juan", 29, 16)]
    chat = Chat()

    texto, botones = chat.decir("Me canceló Juan el martes")
    assert "¿Cuál de los dos turnos?" in texto
    assert list(botones) == ["mar 22/12 16:00", "mar 29/12 16:00", "Cancelar"]

    texto, _ = chat.tocar("mar 22/12 16:00")
    assert "¿Cancelo este turno?" in texto and "22/12" in texto
    assert agenda.cancelados == []  # Elegir el turno todavía no cambia nada.

    chat.tocar("Confirmar")
    assert agenda.cancelados == ["Juan-22"]


def test_al_mover_tambien_pregunta(agenda):
    agenda.turnos = [evento("Juan", 22, 16), evento("Juan", 29, 16)]
    chat = Chat()
    assert "¿Cuál de los dos turnos?" in chat.decir("Pasá a Juan del martes al jueves a las 11")[0]
    texto, _ = chat.tocar("mar 29/12 16:00")
    assert "Ahora: martes 29/12" in texto and "¿Lo paso al jueves 24/12 a las 11:00?" in texto


def test_no_pregunta_si_hay_un_solo_turno(agenda):
    agenda.turnos = [evento("Juan", 22, 16)]
    texto, botones = Chat().decir("Me canceló Juan el martes")
    assert "22/12" in texto and "Confirmar" in botones


def test_avisa_si_el_unico_es_el_de_la_semana_proxima(agenda):
    agenda.turnos = [evento("Juan", 22, 8), evento("Juan", 29, 8)]  # El de hoy ya terminó.
    chat = Chat()
    texto, botones = chat.decir("Me canceló Juan el martes")
    assert "Para hoy no encontré" in chat.mensajes[0][0]
    assert "29/12" in texto and "Confirmar" in botones


def test_lista_los_turnos_del_dia_sin_botones(agenda):
    agenda.turnos = [evento("Juan", 22, 16), evento("Ana", 23, 9), evento("Pedro", 23, 14)]
    chat = Chat()
    assert chat.decir("¿Qué turnos tengo mañana?") == (
        "Tus turnos:\n\nMiércoles 23/12:\n• 09:00 a 09:50: Ana\n• 14:00 a 14:50: Pedro", {})
    assert "Pedro" in chat.decir("¿Qué turnos tengo mañana a la tarde?")[0]
    assert "Ana" not in chat.mensajes[-1][0]
    assert "No tenés turnos" in chat.decir("¿Qué turnos tengo el jueves?")[0]


def test_si_hoy_es_martes_y_pregunta_por_el_martes_muestra_los_dos(agenda):
    agenda.turnos = [evento("Juan", 22, 16), evento("Ana", 23, 9), evento("Pedro", 29, 14)]
    texto, _ = Chat().decir("¿Qué turnos tengo el martes?")
    assert "Martes 22/12" in texto and "Martes 29/12" in texto and "Ana" not in texto
