"""Conversaciones completas, con un calendario y un Telegram de mentira."""

import asyncio
from datetime import datetime, time, timedelta
from types import SimpleNamespace

import pytest

import bot
from calendario import Evento
from test_agenda import ficha

MANANA = datetime.now(bot.ZONA).date() + timedelta(days=1)


def evento(titulo, hora, dias=0):
    inicio = datetime.combine(MANANA + timedelta(days=dias), time(hora), tzinfo=bot.ZONA)
    return Evento(f"{titulo}-{dias}-{hora}", titulo, inicio, inicio + timedelta(minutes=50))


class Chat:
    """Guarda lo que contesta el bot y permite tocar sus botones."""

    def __init__(self, monkeypatch, eventos, fichas=()):
        self.eventos, self.cambios, self.mensajes = list(eventos), [], []
        self.context = SimpleNamespace(user_data={})
        self.usuaria = SimpleNamespace(id=1)
        abierto = {dia: "08:00-20:00" for dia in bot.HORARIO_POR_DEFECTO}
        monkeypatch.setattr(bot, "HORARIO", bot.leer_horario(abierto, 50, 60))
        monkeypatch.setattr(bot, "AUTORIZADOS", {1})
        monkeypatch.setattr(bot, "leer_fichas", lambda: list(fichas))
        monkeypatch.setattr(bot.calendario, "eventos", lambda _, desde, hasta: [
            e for e in self.eventos if e.inicio < hasta and desde < e.fin])
        monkeypatch.setattr(bot.calendario, "cancelar_turno", self._cancelar)
        monkeypatch.setattr(bot.calendario, "mover_turno", self._anotar("mover"))
        monkeypatch.setattr(bot.calendario, "crear_turno", self._anotar("crear"))

    def _cancelar(self, _, evento):
        self.eventos.remove(evento)
        self.cambios.append(("cancelar", evento.titulo))

    def _anotar(self, accion):
        def hacer(_, quien, *resto):
            self.cambios.append((accion, getattr(quien, "titulo", quien)))
            return "link"
        return hacer

    async def _responder(self, texto, reply_markup=None):
        botones = [b for fila in reply_markup.inline_keyboard for b in fila] if reply_markup else []
        self.mensajes.append((texto, {b.text: b.callback_data for b in botones}))

    @property
    def texto(self):
        return self.mensajes[-1][0]

    @property
    def botones(self):
        return list(self.mensajes[-1][1])

    def decir(self, texto):
        mensaje = SimpleNamespace(text=texto, reply_text=self._responder)
        asyncio.run(bot.recibir_texto(SimpleNamespace(effective_user=self.usuaria, message=mensaje), self.context))

    def tocar(self, empieza_con):
        dato = next(d for b, d in self.mensajes[-1][1].items() if b.startswith(empieza_con))

        async def nada(*_):
            pass
        consulta = SimpleNamespace(data=dato, answer=nada, edit_message_text=nada,
                                   message=SimpleNamespace(reply_text=self._responder, reply_markup=None))
        asyncio.run(bot.responder_boton(
            SimpleNamespace(effective_user=self.usuaria, message=None, callback_query=consulta), self.context))


def test_encuentra_un_apellido_que_suena_igual(monkeypatch):
    chat = Chat(monkeypatch, [evento("Turno: Laura Giménez", 10)])
    chat.decir("Me canceló Jiménez")
    assert "¿Cancelo este turno?" in chat.texto and "Laura Giménez" in chat.texto
    assert chat.cambios == []
    chat.tocar("Confirmar")
    assert chat.cambios == [("cancelar", "Turno: Laura Giménez")]


def test_avisa_si_el_nombre_solo_se_parece(monkeypatch):
    chat = Chat(monkeypatch, [evento("Turno: Ana", 10)])
    chat.decir("Me canceló Ana Gómez")
    assert "No encontré «Ana Gómez» tal cual" in chat.texto
    assert chat.botones == ["Confirmar", "No, dejarlo"]


def test_con_varios_pregunta_y_elegir_todavia_no_cambia_nada(monkeypatch):
    chat = Chat(monkeypatch, [evento("Turno: Ana Gómez", 10), evento("Turno: Ana Ruiz", 11)])
    chat.decir("Me canceló Ana")
    assert chat.texto == "¿Cuál es el turno de Ana?"
    assert [b.split(",")[0] for b in chat.botones] == ["Ana Gómez", "Ana Ruiz", "Dejarlo así"]
    chat.tocar("Ana Ruiz")
    assert "¿Cancelo este turno?" in chat.texto and "Ana Ruiz" in chat.texto
    assert chat.cambios == []
    chat.tocar("Confirmar")
    assert chat.cambios == [("cancelar", "Turno: Ana Ruiz")]


def test_dejarlo_asi_no_cambia_nada(monkeypatch):
    chat = Chat(monkeypatch, [evento("Turno: Ana Gómez", 10), evento("Turno: Ana Ruiz", 11)])
    chat.decir("Me canceló Ana")
    chat.tocar("Dejarlo así")
    assert chat.cambios == [] and len(chat.mensajes) == 1


@pytest.mark.parametrize("boton, agendado", [("Ana Ruiz", "Ana Ruiz"), ("Otra persona", "Ana")])
def test_al_agendar_pregunta_de_quien_es_la_ficha(monkeypatch, boton, agendado):
    chat = Chat(monkeypatch, [], [ficha("Ana Gómez"), ficha("Ana Ruiz")])
    chat.decir("Anotame a Ana mañana a las 10 de la mañana")
    assert chat.botones == ["Ana Gómez", "Ana Ruiz", "Otra persona", "Dejarlo así"]
    chat.tocar(boton)
    assert f"¿Agendo a {agendado} el" in chat.texto and chat.cambios == []
    chat.tocar("Confirmar")
    assert chat.cambios == [("crear", agendado)]


def test_al_agendar_no_confunde_a_un_paciente_nuevo_con_uno_parecido(monkeypatch):
    chat = Chat(monkeypatch, [], [ficha("Juana Pérez")])
    chat.decir("Anotame a Juan Pérez mañana a las 10 de la mañana")
    assert chat.botones == ["Juana Pérez", "Otra persona", "Dejarlo así"]


def test_al_mover_pregunta_de_quien_es_el_turno(monkeypatch):
    chat = Chat(monkeypatch, [evento("Ana", 10)], [ficha("Ana Gómez"), ficha("Ana Ruiz", disponibilidad="todos 15-18")])
    chat.decir("Reagendame a Ana")
    assert "¿De quién es el turno «Ana»" in chat.texto
    chat.tocar("Ana Ruiz")
    assert "le sirven a Ana Ruiz" in chat.texto and "10:00," not in chat.texto
    assert chat.cambios == []


def test_despues_de_cancelar_no_sugiere_mover_a_una_fija(monkeypatch):
    eventos = [evento("Turno: Luis Paz", 10), evento("Ana", 15)]
    chat = Chat(monkeypatch, eventos, [ficha("Ana Gómez", "fijo")])
    chat.decir("Me canceló Luis Paz")
    chat.tocar("Confirmar")
    assert "Descarté: Ana Gómez (en el calendario: «Ana»): tiene horario fijo" in chat.texto and chat.botones == []


def test_despues_de_cancelar_pregunta_que_ana_es(monkeypatch):
    eventos = [evento("Turno: Luis Paz", 10), evento("Ana", 15)]
    chat = Chat(monkeypatch, eventos, [ficha("Ana Gómez", "fijo"), ficha("Ana Ruiz")])
    chat.decir("Me canceló Luis Paz")
    chat.tocar("Confirmar")
    assert chat.botones == ["Ana Gómez", "Ana Ruiz", "Otra persona", "Dejarlo así"]
    chat.tocar("Ana Ruiz")
    assert chat.botones == ["1. Pasar a Ana a las 10:00"]
    assert chat.cambios == [("cancelar", "Turno: Luis Paz")]


@pytest.fixture
def es_martes(monkeypatch):
    class RelojFijo(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 22, 9, 0, tzinfo=bot.ZONA).astimezone(tz)
    monkeypatch.setattr(bot, "datetime", RelojFijo)


def el_martes(titulo, dia, hora):
    inicio = datetime(2026, 12, dia, hora, tzinfo=bot.ZONA)
    return Evento(f"{titulo}-{dia}", titulo, inicio, inicio + timedelta(minutes=50))


def test_hoy_o_la_semana_que_viene_con_un_nombre_que_suena_igual(monkeypatch, es_martes):
    chat = Chat(monkeypatch, [el_martes("Turno: Laura Giménez", d, 16) for d in (22, 29)])
    chat.decir("Me canceló Jiménez el martes")
    assert "¿Cuál de los dos turnos?" in chat.texto
    chat.tocar("mar 29/12")
    assert "¿Cancelo este turno?" in chat.texto and "29/12" in chat.texto and chat.cambios == []


def test_dos_personas_en_dias_distintos_se_preguntan_por_nombre(monkeypatch, es_martes):
    chat = Chat(monkeypatch, [el_martes("Ana Gómez", 22, 16), el_martes("Ana Ruiz", 29, 16)])
    chat.decir("Me canceló Ana el martes")
    assert chat.botones == ["Ana Gómez, martes 22/12 a las 16:00", "Ana Ruiz, martes 29/12 a las 16:00", "Dejarlo así"]


def test_la_lista_del_dia_aclara_el_nombre_o_lo_deja_como_esta(monkeypatch, es_martes):
    turnos = [el_martes("Ana", 23, 10), el_martes("Luis", 23, 11)]
    chat = Chat(monkeypatch, turnos, [ficha("Ana Gómez"), ficha("Ana Ruiz"), ficha("Luis Paz")])
    chat.decir("¿Qué turnos tengo mañana?")
    assert "10:50: Ana\n" in chat.texto and "Luis Paz (en el calendario: «Luis»)" in chat.texto
    assert chat.botones == []
