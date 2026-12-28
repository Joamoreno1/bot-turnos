"""Bot de Telegram para que la profesional maneje su agenda por audio o texto."""

import asyncio
import logging
import os
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from itertools import groupby
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import calendario
import pacientes
from agenda import (
    admite,
    dentro_del_horario,
    fichas_del_turno,
    fichas_por_nombre,
    flexibilidad,
    hay_que_preguntar,
    leer_horario,
    se_pisa,
    sugerir_adelantos,
    turnos_de,
    turnos_del_dia,
    turnos_libres,
    un_turno_por_persona,
)
from interprete import PedidoIncompleto, interpretar
from nombres import palabras

CARPETA = Path(__file__).parent
load_dotenv(CARPETA / ".env")

ZONA = ZoneInfo(os.getenv("ZONA_HORARIA", "America/Argentina/Cordoba"))
CALENDARIO = os.getenv("CALENDARIO_ID", "primary")
DURACION = int(os.getenv("DURACION_MINUTOS", "50"))
DURACION_PAREJA = int(os.getenv("DURACION_PAREJA_MINUTOS", "90"))
MODELO = os.getenv("MODELO_WHISPER", "small")
AUTORIZADOS = {int(x) for x in os.getenv("USUARIOS_AUTORIZADOS", "").split(",") if x.strip()}
# A quién avisarle por Telegram cuando hay que renovar el permiso de Google.
RESPONSABLE = int(os.getenv("RESPONSABLE_ID") or 0)
RESPONSABLE_NOMBRE = os.getenv("RESPONSABLE_NOMBRE") or "quien mantiene el bot"
PACIENTES = CARPETA / os.getenv("PACIENTES_ARCHIVO", "pacientes.csv")

HORARIO_POR_DEFECTO = {
    "lunes": "09:00-12:00 online",
    "martes": "09:00-11:00 online",
    "miercoles": "09:00-16:00 presencial",
    "jueves": "09:00-15:00 presencial",
    "viernes": "09:00-14:00 presencial",
    "sabado": "",
    "domingo": "",
}
HORARIO = leer_horario(
    {dia: os.getenv(f"HORARIO_{dia.upper()}", texto) for dia, texto in HORARIO_POR_DEFECTO.items()},
    DURACION,
    int(os.getenv("TURNOS_CADA_MINUTOS", "60")),
)
MAX_BOTONES = 12
MAX_SUGERENCIAS = 4
AVISAR_CADA = timedelta(hours=12)  # Para no repetirle el aviso al responsable en cada mensaje.
DIAS_BUSQUEDA = 60  # Hasta dónde mirar para encontrar el turno de un paciente.
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
ETIQUETAS = {"comodin": "comodín", "confianza": "de confianza", "normal": "", "fijo": "fijo"}

# httpx registra las URL completas, que incluyen el token del bot.
logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bot")


@dataclass(frozen=True)
class Propuesta:
    """Lo que se ofreció con botones y espera respuesta."""
    accion: str  # "agendar", "mover" o "cancelar"
    paciente: str
    opciones: list[datetime]
    duracion: timedelta
    evento: calendario.Evento | None = None  # El turno a mover o cancelar.
    acepta_superposicion: bool = False


@dataclass(frozen=True)
class Pregunta:
    """Se preguntó de quién se habla. Elegir no cambia nada: solo sigue con el pedido."""
    opciones: list[tuple[str, object]]  # (texto del botón, lo que significa)
    seguir: Callable[[object], Awaitable[None]]


# ---------- Textos ----------

def fecha_hora(t: datetime) -> str:
    t = t.astimezone(ZONA)
    return f"{DIAS[t.weekday()]} {t:%d/%m} a las {t:%H:%M}"


def hora_alla(t: datetime, ficha) -> str:
    """" (21:00 en Madrid)" si el paciente vive en otro huso horario."""
    if ficha is None:
        return ""
    alla = t.astimezone(ficha.zona)
    if alla.utcoffset() == t.astimezone(ZONA).utcoffset():
        return ""
    return f" ({alla:%H:%M} en {ficha.zona.key.split('/')[-1].replace('_', ' ')})"


def boton_de(t: datetime) -> str:
    t = t.astimezone(ZONA)
    return f"{DIAS[t.weekday()][:3]} {t:%d/%m %H:%M}"


def lista_por_dia(turnos: list[datetime]) -> str:
    return "\n".join(
        f"{DIAS[dia.weekday()].capitalize()} {dia:%d/%m}: " + ", ".join(f"{t:%H:%M}" for t in grupo)
        for dia, grupo in groupby(turnos, key=lambda t: t.date())
    )


def lista_de_turnos(dia, eventos, fichas) -> str:
    """El día como título y un renglón por turno."""
    lineas = [f"{DIAS[dia.weekday()].capitalize()} {dia:%d/%m}:"]
    for e in eventos:
        posibles = fichas_del_turno(e.titulo, fichas)
        # Si no se sabe de quién es, queda como está escrito en el calendario.
        ficha = posibles.lista[0] if posibles.lista and not hay_que_preguntar(posibles) else None
        desde, hasta = e.inicio.astimezone(ZONA), e.fin.astimezone(ZONA)
        lineas.append(f"• {desde:%H:%M} a {hasta:%H:%M}: {nombre_aclarado(e, ficha) or 'sin título'}"
                      f"{hora_alla(e.inicio, ficha)}")
    return "\n".join(lineas if eventos else [*lineas, "No tenés turnos."])


def nombre_en_calendario(evento) -> str:
    return evento.titulo.removeprefix("Turno: ")


def nombre_de(evento, ficha) -> str:
    return ficha.nombre if ficha else nombre_en_calendario(evento)


def nombre_aclarado(evento, ficha) -> str:
    """El nombre de la ficha y, si en el calendario figura distinto, también ese."""
    nombre, escrito = nombre_de(evento, ficha), nombre_en_calendario(evento)
    return nombre if palabras(nombre) == palabras(escrito) else f"{nombre} (en el calendario: «{escrito}»)"


def duracion_de(ficha) -> timedelta:
    return timedelta(minutes=DURACION_PAREJA if ficha and ficha.tipo == "pareja" else DURACION)


def tiempo(t: timedelta) -> str:
    h, m = divmod(int(t.total_seconds()) // 60, 60)
    return " ".join(p for p in (f"{h} h" if h else "", f"{m} min" if m else "") if p)


def enlace_whatsapp(sugerencia) -> str:
    """Abre el WhatsApp de la profesional con el mensaje escrito; ella lo revisa y lo manda."""
    ficha = sugerencia.ficha
    antes = sugerencia.evento.inicio.astimezone(ficha.zona)
    despues = sugerencia.inicio.astimezone(ficha.zona)
    texto = (f"Hola {ficha.nombre.split()[0]}, ¿te vendría bien adelantar tu sesión del "
             f"{DIAS[antes.weekday()]} {antes:%d/%m} de las {antes:%H:%M} a las {despues:%H:%M}?")
    return f"https://wa.me/{ficha.whatsapp}?text={quote(texto)}"


# ---------- Telegram ----------

async def autorizado(update: Update) -> bool:
    if update.effective_user.id in AUTORIZADOS:
        return True
    if update.message:
        await update.message.reply_text(
            f"No tenés permiso para usar este bot. Tu ID es {update.effective_user.id}."
        )
    return False


async def inicio(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await autorizado(update):
        await update.message.reply_text(
            "Mandame un audio o un texto, por ejemplo:\n"
            "• Me canceló Juan Pérez el martes\n"
            "• ¿Qué turnos tengo mañana?\n"
            "• ¿Qué huecos tengo el jueves a la tarde?\n"
            "• Reagendame a Juan Pérez para la semana que viene\n"
            "• Pasá a Juan Pérez del martes al jueves a las 10\n"
            "• Anotame a Juan Pérez el martes a las 10"
        )


async def recibir_texto(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await autorizado(update):
        await proponer(update, context, update.message.text)


async def recibir_audio(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await autorizado(update):
        return
    from transcripcion import transcribir  # Tarda en cargar: solo cuando hace falta.

    await update.message.chat.send_action("typing")
    adjunto = update.message.voice or update.message.audio
    archivo = await adjunto.get_file()
    with tempfile.TemporaryDirectory() as carpeta:  # El audio se borra al terminar.
        ruta = Path(carpeta) / "audio"
        await archivo.download_to_drive(ruta)
        texto = await asyncio.to_thread(transcribir, str(ruta), MODELO)
    if not texto:
        await update.message.reply_text("No se escuchó nada. ¿Lo mandás de nuevo?")
        return
    await update.message.reply_text(f"Escuché: «{texto}»")
    await proponer(update, context, texto)


async def leer_eventos(desde: datetime, hasta: datetime) -> list[calendario.Evento]:
    return await asyncio.to_thread(calendario.eventos, CALENDARIO, desde, hasta)


def leer_fichas() -> list:
    return pacientes.cargar(PACIENTES, ZONA)


async def buscar_turnos(pedido, fichas, ahora: datetime):
    """El próximo turno de cada persona que puede ser la nombrada, y si el nombre coincide.

    Si dijo el día, solo los de ese día. Si no se sabe si habla de hoy o de la semana
    próxima, puede haber dos por persona.
    """
    turnos = await leer_eventos(ahora, ahora + timedelta(days=DIAS_BUSQUEDA))
    if pedido.accion == "cancelar" and pedido.inicio:
        turnos = [e for e in turnos if e.inicio.astimezone(ZONA).time() == pedido.inicio.time()]
    fechas = fechas_de(pedido)
    if fechas:
        turnos = [e for e in turnos if e.inicio.astimezone(ZONA).date() in fechas]
    encontrados = turnos_de(pedido.paciente, turnos, None, ZONA)
    por_fecha = [[e for e in encontrados.lista if e.inicio.astimezone(ZONA).date() == f] for f in fechas]
    return (
        [e for grupo in por_fecha or [encontrados.lista] for e in un_turno_por_persona(grupo, fichas)],
        encontrados.seguras,
    )


def son_hoy_y_la_proxima(turnos, pedido) -> bool:
    """Si es la misma persona y la única duda es cuál de los dos días."""
    dias = [e.inicio.astimezone(ZONA).date() for e in turnos]
    return dias == [pedido.origen, pedido.otra_fecha] and len({palabras(e.titulo) for e in turnos}) == 1


def fechas_de(pedido) -> list:
    """Los días de los que puede estar hablando; vacío si no dijo ninguno."""
    return [f for f in (pedido.origen, pedido.otra_fecha) if f]


async def proponer(update: Update, context: ContextTypes.DEFAULT_TYPE, texto: str) -> None:
    responder = update.message.reply_text
    ahora = datetime.now(ZONA)
    try:
        pedido = interpretar(texto, ahora)
        fichas = leer_fichas()
    except PedidoIncompleto as error:
        await responder(f"{error}\nMandame el pedido completo de nuevo.")
        return
    except pacientes.FichaInvalida as error:
        await responder(f"Hay un error en la planilla de pacientes:\n{error}")
        return

    if pedido.accion == "turnos":
        await mostrar_turnos(responder, pedido, fichas)
        return

    if pedido.accion in ("cancelar", "mover"):
        turnos, seguros = await buscar_turnos(pedido, fichas, ahora)
        if not turnos:
            cuando = " ni el ".join(f"{fecha:%d/%m}" for fecha in fechas_de(pedido))
            cuando = f" el {cuando}" if cuando else ""
            await responder(f"No encontré ningún turno de {pedido.paciente}{cuando}.")
            return
        if all(e.inicio.astimezone(ZONA).date() == pedido.otra_fecha for e in turnos):
            await responder("Para hoy no encontré un turno pendiente. Te muestro el de la semana que viene.")
        if len(turnos) == 1:
            aviso = "" if seguros else (
                f"⚠️ No encontré «{pedido.paciente}» tal cual. Fijate si es este turno.\n\n")
            await seguir_con_turno(responder, context, pedido, fichas, turnos[0], aviso)
        elif seguros and son_hoy_y_la_proxima(turnos, pedido):
            hoy, proximo = turnos
            await preguntar(
                responder, context,
                f"{hoy.titulo}\n¿Cuál de los dos turnos?\n\n"
                f"• El de hoy, {fecha_hora(hoy.inicio)}\n"
                f"• El de la semana que viene, {fecha_hora(proximo.inicio)}",
                [(boton_de(e.inicio), e) for e in turnos],
                lambda evento: seguir_con_turno(responder, context, pedido, fichas, evento),
                salir="Cancelar",
            )
        else:
            await preguntar(
                responder, context, f"¿Cuál es el turno de {pedido.paciente}?",
                [(f"{nombre_en_calendario(e)}, {fecha_hora(e.inicio)}", e) for e in turnos],
                lambda evento: seguir_con_turno(responder, context, pedido, fichas, evento),
            )
        return

    if not pedido.paciente:
        await ofrecer_horarios(responder, context, pedido, None)
        return
    await con_ficha(
        responder, context, f"¿Quién es {pedido.paciente}?", fichas_por_nombre(pedido.paciente, fichas),
        lambda ficha: ofrecer_horarios(responder, context, pedido, ficha),
    )


async def mostrar_turnos(responder, pedido, fichas) -> None:
    """Responde "¿qué turnos tengo mañana?". Solo lee el calendario."""
    ultimo = pedido.otra_fecha or pedido.hasta
    eventos = await leer_eventos(
        datetime.combine(pedido.desde, time.min, tzinfo=ZONA),
        datetime.combine(ultimo + timedelta(days=1), time.min, tzinfo=ZONA),
    )
    if pedido.otra_fecha:  # "El martes", siendo martes: se muestran los dos.
        dias = [pedido.desde, pedido.otra_fecha]
    else:
        dias = [pedido.desde + timedelta(days=n) for n in range((pedido.hasta - pedido.desde).days + 1)]
    por_dia = [(dia, turnos_del_dia(eventos, dia, pedido.momento, ZONA)) for dia in dias]
    if pedido.desde != pedido.hasta:  # En una semana, los días vacíos no se nombran.
        por_dia = [(dia, turnos) for dia, turnos in por_dia if turnos]
    texto = "\n\n".join(lista_de_turnos(dia, turnos, fichas) for dia, turnos in por_dia)
    franja = {"manana": " a la mañana", "tarde": " a la tarde", "noche": " a la noche"}.get(pedido.momento, "")
    await responder(f"Tus turnos{franja}:\n\n{texto}" if texto else f"No tenés turnos{franja} en esos días.")


async def seguir_con_turno(responder, context, pedido, fichas, evento, aviso: str = "") -> None:
    """Ya se sabe qué turno es: pide confirmación para cancelarlo u ofrece adónde moverlo."""
    if pedido.accion == "cancelar":
        await ofrecer(responder, context,
                      f"{aviso}¿Cancelo este turno?\n\n{evento.titulo}\n{fecha_hora(evento.inicio).capitalize()}",
                      Propuesta("cancelar", evento.titulo, [evento.inicio], evento.fin - evento.inicio, evento))
        return
    await con_ficha(
        responder, context, f"¿De quién es el turno «{evento.titulo}» del {fecha_hora(evento.inicio)}?",
        fichas_del_turno(evento.titulo, fichas, pedido.paciente),
        lambda ficha: ofrecer_horarios(responder, context, pedido, ficha, evento, aviso),
    )


async def con_ficha(responder, context, pregunta: str, posibles, seguir) -> None:
    """Sigue con la ficha del paciente, o con None si no tiene. Si hay dudas, pregunta."""
    if hay_que_preguntar(posibles):
        opciones = [(f.nombre, f) for f in posibles.lista]
        await preguntar(responder, context, pregunta, opciones, seguir, ("Otra persona", None))
    else:
        await seguir(posibles.lista[0] if posibles.lista else None)


async def ofrecer_horarios(responder, context, pedido, ficha, evento=None, aviso_nombre: str = "") -> None:
    """Pide confirmación si dijo la hora; si no, muestra los huecos."""
    ahora = datetime.now(ZONA)
    encabezado = ""
    if evento:
        paciente, duracion = nombre_de(evento, ficha), evento.fin - evento.inicio
        encabezado = f"{aviso_nombre}{evento.titulo}\nAhora: {fecha_hora(evento.inicio)}\n\n"
    else:
        paciente = ficha.nombre if ficha else pedido.paciente
        duracion = duracion_de(ficha)

    if pedido.inicio:
        fin = pedido.inicio + duracion
        ocupado = se_pisa(pedido.inicio, fin, await leer_eventos(pedido.inicio, fin),
                          evento.id if evento else None)
        avisos = []
        if ocupado:
            avisos.append("⚠️ Ya hay algo agendado en ese horario.")
        if not dentro_del_horario(pedido.inicio, fin, HORARIO, ZONA):
            avisos.append("⚠️ Queda fuera de tu horario de atención.")
        if motivo := admite(ficha, pedido.inicio, fin, HORARIO, ZONA):
            avisos.append(f"⚠️ {ficha.nombre} {motivo}.")
        aviso = "\n\n" + "\n".join(avisos) if avisos else ""
        pregunta = "¿Lo paso al" if evento else f"¿Agendo a {paciente} el"
        await ofrecer(
            responder, context,
            f"{encabezado}{pregunta} {fecha_hora(pedido.inicio)}{hora_alla(pedido.inicio, ficha)}?{aviso}",
            Propuesta("mover" if evento else "agendar", paciente, [pedido.inicio], duracion, evento, ocupado),
        )
        return

    eventos = await leer_eventos(
        datetime.combine(pedido.desde, time.min, tzinfo=ZONA),
        datetime.combine(pedido.hasta + timedelta(days=1), time.min, tzinfo=ZONA),
    )
    libres = turnos_libres(
        eventos, pedido.desde, pedido.hasta, pedido.momento, HORARIO, ahora, duracion, ficha
    )
    if not libres:
        filtro = f" que le sirvan a {ficha.nombre}" if ficha else ""
        await responder(f"{encabezado}No te quedan huecos{filtro} en esos días.")
        return
    titulo = f"Horarios libres que le sirven a {ficha.nombre}" if ficha else "Tenés libre"
    mensaje = f"{encabezado}{titulo}:\n{lista_por_dia(libres)}"
    if ficha and hora_alla(libres[0], ficha):
        horas = (libres[0].astimezone(ficha.zona).utcoffset() - libres[0].utcoffset()) / timedelta(hours=1)
        mensaje += f"\n(En tu hora. Para {ficha.nombre.split()[0]} son {horas:+g} h.)"
    if not pedido.paciente:
        await responder(mensaje)
        return
    pregunta = "¿A cuál lo paso?" if evento else f"¿En cuál anoto a {paciente}?"
    if len(libres) > MAX_BOTONES:
        pregunta += "\nTe dejo los primeros en botones; para otro, decime el día y la hora."
    await ofrecer(responder, context, f"{mensaje}\n\n{pregunta}",
                  Propuesta("mover" if evento else "agendar", paciente, libres[:MAX_BOTONES], duracion, evento))


def guardar(context, propuesta: Propuesta | Pregunta) -> str:
    clave = uuid4().hex[:12]
    context.user_data.setdefault("pendientes", {})[clave] = propuesta
    return clave


async def preguntar(responder, context, texto: str, opciones, seguir, ninguna=None, salir="Dejarlo así") -> None:
    """Un botón por candidato. `ninguna` es la opción de que no sea ninguno de ellos."""
    if len(opciones) > MAX_BOTONES:
        texto += "\nSon muchos: te muestro los primeros. Si no está, decímelo con nombre, apellido y día."
    opciones = opciones[:MAX_BOTONES] + ([ninguna] if ninguna else [])
    clave = guardar(context, Pregunta(opciones, seguir))
    filas = [[InlineKeyboardButton(boton, callback_data=f"{clave}:{i}")] for i, (boton, _) in enumerate(opciones)]
    filas.append([InlineKeyboardButton(salir, callback_data=f"{clave}:no")])
    await responder(texto, reply_markup=InlineKeyboardMarkup(filas))


async def ofrecer(responder, context, texto: str, propuesta: Propuesta) -> None:
    clave = guardar(context, propuesta)
    if len(propuesta.opciones) == 1:
        filas = [[InlineKeyboardButton("Confirmar", callback_data=f"{clave}:0")]]
    else:
        botones = [
            InlineKeyboardButton(boton_de(t), callback_data=f"{clave}:{i}")
            for i, t in enumerate(propuesta.opciones)
        ]
        filas = [botones[i:i + 2] for i in range(0, len(botones), 2)]
    salir = "No, dejarlo" if propuesta.accion == "cancelar" else "Cancelar"
    filas.append([InlineKeyboardButton(salir, callback_data=f"{clave}:no")])
    await responder(texto, reply_markup=InlineKeyboardMarkup(filas))


async def responder_boton(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    consulta = update.callback_query
    await consulta.answer()
    if not await autorizado(update):
        return
    clave, eleccion = consulta.data.split(":")
    pendientes = context.user_data.setdefault("pendientes", {})
    # Se saca antes de actuar para que un doble toque no lo haga dos veces.
    propuesta = pendientes.pop(clave, None)
    if propuesta is None:
        return await _editar_vencido(consulta)
    if isinstance(propuesta, Pregunta):
        await responder_pregunta(consulta, pendientes, clave, propuesta, eleccion)
        return
    if eleccion == "no":
        await consulta.edit_message_text("Listo, no cambié nada.")
        return

    inicio, evento = propuesta.opciones[int(eleccion)], propuesta.evento
    fin = inicio + propuesta.duracion
    try:
        if propuesta.accion == "cancelar":
            await asyncio.to_thread(calendario.cancelar_turno, CALENDARIO, evento)
        else:
            # Pudo ocuparse mientras el mensaje esperaba respuesta.
            if not propuesta.acepta_superposicion and se_pisa(
                inicio, fin, await leer_eventos(inicio, fin), evento.id if evento else None
            ):
                await consulta.edit_message_text("Ese horario se acaba de ocupar. Pedime los huecos de nuevo.")
                return
            if evento:
                link = await asyncio.to_thread(calendario.mover_turno, CALENDARIO, evento, inicio)
            else:
                link = await asyncio.to_thread(
                    calendario.crear_turno, CALENDARIO, propuesta.paciente, inicio,
                    int(propuesta.duracion.total_seconds()) // 60,
                )
    except Exception:
        pendientes[clave] = propuesta  # Así puede volver a tocar el botón.
        raise

    if propuesta.accion == "cancelar":
        await consulta.edit_message_text(f"✅ Cancelado: {evento.titulo}, {fecha_hora(evento.inicio)}")
        await sugerir(consulta.message.reply_text, context, evento)
        return
    hecho = f"✅ {evento.titulo}, movido al" if evento else f"✅ {propuesta.paciente}, agendado el"
    await consulta.edit_message_text(f"{hecho} {fecha_hora(inicio)}\n\n{link}")


async def responder_pregunta(consulta, pendientes, clave: str, pregunta: Pregunta, eleccion: str) -> None:
    if eleccion == "no":
        await consulta.edit_message_text("Listo, lo dejo así.")
        return
    boton, valor = pregunta.opciones[int(eleccion)]
    try:
        await pregunta.seguir(valor)
    except Exception:
        pendientes[clave] = pregunta  # Así puede volver a tocar el botón.
        raise
    await consulta.edit_message_text(f"Elegiste: {boton}")


async def sugerir(responder, context, cancelado: calendario.Evento, elegidas=None) -> None:
    """Después de una cancelación: a quién adelantar para terminar antes ese día.

    Si no se sabe de quién es un turno, primero pregunta; `elegidas` guarda lo que respondió.
    """
    elegidas = elegidas or {}
    ahora = datetime.now(ZONA)
    try:
        fichas = leer_fichas()
    except pacientes.FichaInvalida as error:
        await responder(f"No pude leer la planilla de pacientes:\n{error}")
        return
    dia = cancelado.inicio.astimezone(ZONA).date()
    eventos = await leer_eventos(
        datetime.combine(dia, time.min, tzinfo=ZONA),
        datetime.combine(dia + timedelta(days=1), time.min, tzinfo=ZONA),
    )
    sugerencias, descartados, dudosos = sugerir_adelantos(
        eventos, cancelado.inicio, fichas, HORARIO, ahora, elegidas)
    if dudosos:
        evento, posibles = dudosos[0]
        await preguntar(
            responder, context,
            "Para ver si conviene adelantarlo: "
            f"¿de quién es el turno «{evento.titulo}» del {fecha_hora(evento.inicio)}?",
            [(f.nombre, f) for f in posibles],
            lambda ficha: sugerir(responder, context, cancelado, {**elegidas, evento.id: ficha}),
            ("Otra persona", None),
        )
        return

    lineas, filas = [], []
    if sugerencias:
        lineas.append("Para terminar antes ese día, podrías adelantar a:")
    else:
        lineas.append("No encontré a nadie para adelantar ese día: el hueco queda libre.")
    for n, s in enumerate(sugerencias[:MAX_SUGERENCIAS], start=1):
        nombre = nombre_de(s.evento, s.ficha)
        etiqueta = ETIQUETAS[s.ficha.flexibilidad] if s.ficha else "sin ficha"
        if s.ficha and flexibilidad(s.ficha, s.inicio, ahora) != 0 and s.ficha.flexibilidad == "comodin":
            etiqueta = "comodín, pero faltan menos de 24 h"
        lineas.append(
            f"{n}. {nombre_aclarado(s.evento, s.ficha)}: de las {s.evento.inicio.astimezone(ZONA):%H:%M} a las {s.inicio:%H:%M}"
            f"{hora_alla(s.inicio, s.ficha)}. Terminás {tiempo(s.ahorro)} antes"
            + (f" · {etiqueta}" if etiqueta else "") + "."
        )
        clave = guardar(context, Propuesta("mover", nombre, [s.inicio], s.evento.fin - s.evento.inicio, s.evento))
        corto = nombre.split()[0]
        fila = [InlineKeyboardButton(f"{n}. Pasar a {corto} a las {s.inicio:%H:%M}", callback_data=f"{clave}:0")]
        if s.ficha and s.ficha.whatsapp:
            fila.append(InlineKeyboardButton(f"WhatsApp a {corto}", url=enlace_whatsapp(s)))
        filas.append(fila)
    if descartados:
        lineas.append("\nDescarté: " + "; ".join(
            f"{nombre_aclarado(e, f)}: {motivo}" for e, f, motivo in descartados))
    if sugerencias:
        lineas.append("\nPrimero hablá con el paciente; cuando te confirme, tocá «Pasar a…».")
    await responder("\n".join(lineas), reply_markup=InlineKeyboardMarkup(filas) if filas else None)


async def _editar_vencido(consulta) -> None:
    if consulta.message.reply_markup:  # Si ya se resolvió, no quedan botones.
        await consulta.message.reply_text(
            "Ese pedido ya se procesó o venció. Fijate en el calendario y, si no está, "
            "mandámelo de nuevo."
        )


async def avisar_responsable(app: Application, motivo: str) -> bool:
    """Le cuenta al responsable que hay que renovar el permiso. False si no se pudo."""
    if not RESPONSABLE:
        log.warning("RESPONSABLE_ID está vacío: no hay a quién avisarle por Telegram.")
        return False
    ahora = datetime.now(ZONA)
    ultimo = app.bot_data.get("ultimo_aviso_permiso")
    if ultimo and ahora - ultimo < AVISAR_CADA:
        return True
    try:
        await app.bot.send_message(
            RESPONSABLE,
            f"⚠️ El bot de turnos no puede usar Google Calendar.\n{motivo}\n\n"
            "Para arreglarlo, en la computadora del bot corré:\npython calendario.py\n\n"
            "No hace falta reiniciar el bot. Si pasa cada 7 días, la app de Google sigue en "
            "modo de prueba: los pasos para cambiarlo están en el README.",
        )
    except TelegramError as error:  # Por ejemplo, si nunca le mandó /start al bot.
        log.warning("No pude avisarle al responsable por Telegram: %s", error)
        return False
    app.bot_data["ultimo_aviso_permiso"] = ahora
    return True


async def revisar_permiso(app: Application) -> None:
    """Al arrancar: si el permiso venció, avisa y sigue, para poder contestarle a ella."""
    if not AUTORIZADOS:
        return
    try:
        await asyncio.to_thread(calendario.credenciales)
    except calendario.PermisoVencido as error:
        log.error("%s El bot arranca igual, pero sin calendario. Corré: python calendario.py", error)
        await avisar_responsable(app, str(error))


async def ante_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    if isinstance(context.error, calendario.PermisoVencido):
        log.error("%s Corré: python calendario.py", context.error)
        avisado = await avisar_responsable(context.application, str(context.error))
        if isinstance(update, Update) and update.effective_message:
            pedido = (f"Ya le avisé a {RESPONSABLE_NOMBRE} para que lo arregle." if avisado
                      else f"Avisale a {RESPONSABLE_NOMBRE} así lo arregla.")
            await update.effective_message.reply_text(
                "No puedo entrar a Google Calendar porque hay que renovar el permiso. No es por algo que "
                f"hayas hecho.\n\n{pedido} Lo que no tenga un ✅ no quedó hecho: "
                "pedímelo de nuevo cuando esté arreglado."
            )
        return
    log.error("Error atendiendo un mensaje", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text(
            "Algo falló. Fijate en el calendario si el cambio quedó hecho antes de reintentar."
        )


def crear_app(token: str) -> Application:
    app = Application.builder().token(token).post_init(revisar_permiso).build()
    app.add_handler(CommandHandler("start", inicio))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, recibir_audio))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, recibir_texto))
    app.add_handler(CallbackQueryHandler(responder_boton))
    app.add_error_handler(ante_error)
    return app


def main() -> None:
    token = os.getenv("TELEGRAM_TOKEN")
    if not token:
        raise SystemExit("Falta TELEGRAM_TOKEN en el archivo .env")
    if not AUTORIZADOS:
        log.warning("USUARIOS_AUTORIZADOS está vacío: el bot solo va a responder tu ID.")
    try:
        log.info("Pacientes cargados: %d", len(leer_fichas()))
    except pacientes.FichaInvalida as error:
        log.warning("La planilla de pacientes tiene un error: %s", error)
    crear_app(token).run_polling()


if __name__ == "__main__":
    main()
