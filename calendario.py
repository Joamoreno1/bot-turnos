"""Lectura y escritura de turnos en Google Calendar."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

PERMISOS = ["https://www.googleapis.com/auth/calendar.events"]
CARPETA = Path(__file__).parent
CREDENCIALES = CARPETA / "credentials.json"
TOKEN = CARPETA / "token.json"


def autorizar() -> Credentials:
    """La primera vez abre el navegador; después reutiliza token.json."""
    cred = None
    if TOKEN.exists():
        cred = Credentials.from_authorized_user_file(str(TOKEN), PERMISOS)
    if cred and cred.valid:
        return cred
    if cred and cred.expired and cred.refresh_token:
        cred.refresh(Request())
    else:
        flujo = InstalledAppFlow.from_client_secrets_file(str(CREDENCIALES), PERMISOS)
        cred = flujo.run_local_server(port=0)
    TOKEN.write_text(cred.to_json(), encoding="utf-8")
    return cred


def _servicio():
    return build("calendar", "v3", credentials=autorizar(), cache_discovery=False)


@dataclass(frozen=True)
class Evento:
    id: str
    titulo: str
    inicio: datetime
    fin: datetime


def _momento(valor: str) -> datetime:
    return datetime.fromisoformat(valor.replace("Z", "+00:00"))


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


def cancelar_turno(calendario: str, evento: Evento) -> None:
    """Borra el turno. Si se repite, borra solo esa vez."""
    _servicio().events().delete(calendarId=calendario, eventId=evento.id).execute()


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
