"""Lectura y escritura de turnos en Google Calendar."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

PERMISOS = ["https://www.googleapis.com/auth/calendar.events"]
CARPETA = Path(__file__).parent
CREDENCIALES = CARPETA / "credentials.json"
TOKEN = CARPETA / "token.json"


class PermisoVencido(Exception):
    """Google ya no acepta el permiso guardado, o falta: hay que autorizar de nuevo."""


@contextmanager
def _detectar_permiso_vencido():
    """Distingue un permiso vencido de otras fallas, como quedarse sin internet."""
    try:
        yield
    except RefreshError as error:
        # Google responde "invalid_grant" cuando el permiso venció o fue revocado.
        if "invalid_grant" in str(error):
            raise PermisoVencido("El permiso de Google venció o fue revocado.") from error
        raise


def autorizar() -> None:
    """Abre el navegador para pedir el permiso y lo guarda en token.json."""
    flujo = InstalledAppFlow.from_client_secrets_file(str(CREDENCIALES), PERMISOS)
    cred = flujo.run_local_server(port=0)
    TOKEN.write_text(cred.to_json(), encoding="utf-8")


@_detectar_permiso_vencido()
def credenciales() -> Credentials:
    """El permiso guardado, renovado si hace falta. Nunca abre el navegador."""
    if not TOKEN.exists():
        raise PermisoVencido("Falta token.json: todavía no se autorizó el calendario.")
    try:
        cred = Credentials.from_authorized_user_file(str(TOKEN), PERMISOS)
    except ValueError as error:
        raise PermisoVencido("token.json está dañado.") from error
    if not cred.valid:
        cred.refresh(Request())
        TOKEN.write_text(cred.to_json(), encoding="utf-8")
    return cred


def _servicio():
    return build("calendar", "v3", credentials=credenciales(), cache_discovery=False)


@dataclass(frozen=True)
class Evento:
    id: str
    titulo: str
    inicio: datetime
    fin: datetime


def _momento(valor: str) -> datetime:
    return datetime.fromisoformat(valor.replace("Z", "+00:00"))


@_detectar_permiso_vencido()
def eventos(calendario: str, desde: datetime, hasta: datetime) -> list[Evento]:
    """Eventos que ocupan lugar entre dos momentos, en orden."""
    servicio, pagina, resultado = _servicio(), None, []
    while True:
        respuesta = servicio.events().list(
            calendarId=calendario,
            timeMin=desde.isoformat(),
            timeMax=hasta.isoformat(),
            singleEvents=True,  # Una sesión semanal aparece como turnos separados.
            orderBy="startTime",
            pageToken=pagina,
        ).execute()
        for e in respuesta.get("items", []):
            # Los eventos de día completo (feriados, cumpleaños) no ocupan un turno.
            if "dateTime" in e["start"] and e.get("transparency") != "transparent":
                resultado.append(Evento(
                    e["id"], e.get("summary", ""),
                    _momento(e["start"]["dateTime"]), _momento(e["end"]["dateTime"]),
                ))
        pagina = respuesta.get("nextPageToken")
        if not pagina:
            return resultado


@_detectar_permiso_vencido()
def mover_turno(calendario: str, evento: Evento, inicio: datetime) -> str:
    """Cambia el horario manteniendo la duración. Si se repite, mueve solo esa vez."""
    fin = inicio + (evento.fin - evento.inicio)
    zona = str(inicio.tzinfo)
    return _servicio().events().patch(
        calendarId=calendario,
        eventId=evento.id,
        body={
            "start": {"dateTime": inicio.isoformat(), "timeZone": zona},
            "end": {"dateTime": fin.isoformat(), "timeZone": zona},
        },
    ).execute()["htmlLink"]


@_detectar_permiso_vencido()
def cancelar_turno(calendario: str, evento: Evento) -> None:
    """Borra el turno. Si se repite, borra solo esa vez."""
    _servicio().events().delete(calendarId=calendario, eventId=evento.id).execute()


@_detectar_permiso_vencido()
def crear_turno(calendario: str, paciente: str, inicio: datetime, minutos: int) -> str:
    """Crea el evento y devuelve su link."""
    fin = inicio + timedelta(minutes=minutos)
    zona = str(inicio.tzinfo)
    evento = _servicio().events().insert(
        calendarId=calendario,
        body={
            "summary": f"Turno: {paciente}",
            "start": {"dateTime": inicio.isoformat(), "timeZone": zona},
            "end": {"dateTime": fin.isoformat(), "timeZone": zona},
            "visibility": "private",
        },
    ).execute()
    return evento["htmlLink"]


if __name__ == "__main__":
    autorizar()
    print("Listo: el bot ya puede usar tu Google Calendar.")
