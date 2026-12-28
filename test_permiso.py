"""Qué pasa cuando vence el permiso de Google. Sin internet ni archivos reales."""

import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from google.auth.exceptions import RefreshError, TransportError
from telegram import Update
from telegram.error import Forbidden

import bot
import calendario
from calendario import PermisoVencido

AHORA = datetime(2026, 12, 21, 10, 0, tzinfo=bot.ZONA)
EVENTO = calendario.Evento("1", "Turno: Juan Pérez", AHORA, AHORA + timedelta(minutes=50))


@pytest.fixture
def token(tmp_path, monkeypatch):
    """Un token.json inventado cuyo acceso ya expiró y hay que renovar."""
    ruta = tmp_path / "token.json"
    ruta.write_text(json.dumps({
        "token": "viejo", "refresh_token": "inventado", "client_id": "x", "client_secret": "x",
        "expiry": "2020-01-01T00:00:00Z",
    }), encoding="utf-8")
    monkeypatch.setattr(calendario, "TOKEN", ruta)
    monkeypatch.setattr(calendario, "InstalledAppFlow", Mock(side_effect=AssertionError("abrió el navegador")))
    return ruta


def google_responde(monkeypatch, estado, cuerpo):
    pedir = Mock(return_value=SimpleNamespace(status=estado, headers={}, data=json.dumps(cuerpo).encode()))
    monkeypatch.setattr(calendario, "Request", lambda: pedir)


@pytest.fixture
def vencido(token, monkeypatch):
    google_responde(monkeypatch, 400, {
        "error": "invalid_grant", "error_description": "Token has been expired or revoked."})


# ---------- calendario.py ----------

@pytest.mark.parametrize("usar", [
    calendario.credenciales,
    lambda: calendario.eventos("primary", AHORA, AHORA),
    lambda: calendario.mover_turno("primary", EVENTO, AHORA),
    lambda: calendario.cancelar_turno("primary", EVENTO),
    lambda: calendario.crear_turno("primary", "Juan Pérez", AHORA, 50),
])
def test_reconoce_el_permiso_vencido(vencido, usar):
    with pytest.raises(PermisoVencido, match="venció"):
        usar()


def test_reconoce_el_permiso_revocado_en_medio_de_un_pedido(monkeypatch):
    # El acceso parecía válido, pero Google lo rechaza recién al ejecutar.
    servicio = Mock()
    servicio.events().delete().execute.side_effect = RefreshError("invalid_grant: Token has been revoked.")
    monkeypatch.setattr(calendario, "_servicio", lambda: servicio)
    with pytest.raises(PermisoVencido):
        calendario.cancelar_turno("primary", EVENTO)


def test_sin_token_o_danado_pide_autorizar_sin_abrir_el_navegador(token):
    token.write_text("{roto", encoding="utf-8")
    with pytest.raises(PermisoVencido, match="dañado"):
        calendario.credenciales()
    token.unlink()
    with pytest.raises(PermisoVencido, match="Falta token.json"):
        calendario.credenciales()


def test_quedarse_sin_internet_no_es_un_permiso_vencido(token, monkeypatch):
    monkeypatch.setattr(calendario, "Request", lambda: Mock(side_effect=TransportError("sin internet")))
    with pytest.raises(TransportError):
        calendario.credenciales()


def test_renueva_y_guarda_el_permiso_vigente(token, monkeypatch):
    google_responde(monkeypatch, 200, {"access_token": "nuevo", "expires_in": 3600})
    assert calendario.credenciales().token == "nuevo"
    assert json.loads(token.read_text(encoding="utf-8"))["token"] == "nuevo"


def test_autorizar_pide_permiso_nuevo_aunque_haya_uno_guardado(token, monkeypatch):
    flujo = Mock()
    flujo.from_client_secrets_file().run_local_server().to_json.return_value = '{"token": "nuevo"}'
    monkeypatch.setattr(calendario, "InstalledAppFlow", flujo)
    calendario.autorizar()
    assert token.read_text(encoding="utf-8") == '{"token": "nuevo"}'


# ---------- bot.py ----------

@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(bot, "RESPONSABLE", 99)
    monkeypatch.setattr(bot, "RESPONSABLE_NOMBRE", "Joaquín")
    monkeypatch.setattr(bot, "AUTORIZADOS", {1})
    return SimpleNamespace(bot=AsyncMock(), bot_data={})


def respuesta_ante(app, error):
    """Lo que ella lee cuando un pedido falla con ese error."""
    update = Mock(spec=Update, effective_message=AsyncMock())
    asyncio.run(bot.ante_error(update, SimpleNamespace(error=error, application=app)))
    return update.effective_message.reply_text.await_args.args[0]


def test_le_explica_a_ella_y_le_avisa_al_responsable(app):
    texto = respuesta_ante(app, PermisoVencido("El permiso de Google venció."))
    assert "renovar el permiso" in texto and "Ya le avisé a Joaquín" in texto
    assert "Algo falló" not in texto
    destino, aviso = app.bot.send_message.await_args.args
    assert destino == 99 and "python calendario.py" in aviso


def test_no_repite_el_aviso_hasta_que_pasen_unas_horas(app):
    for _ in range(2):
        assert "Ya le avisé" in respuesta_ante(app, PermisoVencido("Venció."))
    assert app.bot.send_message.await_count == 1
    app.bot_data["ultimo_aviso_permiso"] -= bot.AVISAR_CADA
    respuesta_ante(app, PermisoVencido("Venció."))
    assert app.bot.send_message.await_count == 2


def test_si_no_pudo_avisar_no_dice_que_aviso(app, monkeypatch):
    app.bot.send_message.side_effect = Forbidden("bot was blocked by the user")
    assert "Avisale a Joaquín" in respuesta_ante(app, PermisoVencido("Venció."))
    monkeypatch.setattr(bot, "RESPONSABLE", 0)
    assert "Avisale a Joaquín" in respuesta_ante(app, PermisoVencido("Venció."))


def test_los_demas_errores_siguen_igual(app):
    assert "Algo falló" in respuesta_ante(app, RuntimeError("otra cosa"))
    app.bot.send_message.assert_not_awaited()


def test_arranca_con_el_permiso_vencido_y_avisa(app, vencido):
    asyncio.run(bot.revisar_permiso(app))
    app.bot.send_message.assert_awaited_once()


def test_main_revisa_el_permiso_al_arrancar(monkeypatch, tmp_path):
    arrancadas = []
    monkeypatch.setenv("TELEGRAM_TOKEN", "1:inventado")
    monkeypatch.setattr(bot, "AUTORIZADOS", {1})
    monkeypatch.setattr(bot, "PACIENTES", tmp_path / "no-existe.csv")
    monkeypatch.setattr(bot.Application, "run_polling", lambda app: arrancadas.append(app))
    bot.main()
    assert arrancadas[0].post_init is bot.revisar_permiso
