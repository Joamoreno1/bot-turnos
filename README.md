# Bot de turnos por voz

Asistente de agenda para una profesional que atiende con turnos. Lo usa ella, no los
pacientes: le manda un audio por Telegram y el bot consulta su Google Calendar.

- «Me canceló Juan Pérez el martes» → cancela el turno y le sugiere a quién adelantar
  para terminar antes, con un botón que abre su WhatsApp con el mensaje escrito.
- «¿Qué turnos tengo mañana?» → le lista los turnos agendados ese día.
- «¿Qué huecos tengo el jueves a la tarde?» → le lista los horarios libres.
- «Reagendame a Juan Pérez para la semana que viene» → encuentra su turno y le ofrece
  los huecos en botones.
- «Pasá a Juan Pérez del martes al jueves a las 5» → pide confirmación y lo mueve.
- «Anotame a Juan Pérez el martes a las 4» → pide confirmación y lo crea.

## Cómo funciona

1. `bot.py` recibe el audio o el texto por Telegram.
2. `transcripcion.py` pasa el audio a texto con Whisper, en la propia computadora.
3. `interprete.py` saca acción, paciente, día y hora con reglas, sin IA externa.
4. `agenda.py` calcula los huecos, encuentra el turno de cada paciente y decide a quién adelantar.
5. `nombres.py` reconoce nombres mal transcriptos o incompletos.
6. `pacientes.py` lee las fichas de `pacientes.csv`.
7. `calendario.py` lee, crea y mueve eventos en Google Calendar.

Si dice «Jiménez» y en el calendario figura «Giménez», o si el turno dice solo «Ana», igual
lo encuentra. Cuando puede ser más de una persona, muestra un botón por cada una y elige ella.

Si hoy es martes y dice «me canceló Juan el martes», puede ser el turno de hoy o el de la
semana que viene. Si Juan tiene los dos, el bot le pregunta cuál antes de pedir la confirmación.

Nada cambia sin que ella toque un botón, y solo responden los usuarios autorizados.

## Instalación

Necesitás Python 3.10 o más nuevo.

```
python3 -m venv .venv
source .venv/bin/activate       # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 1. Telegram

1. En Telegram, hablale a `@BotFather`, mandale `/newbot` y seguí los pasos.
2. Copiá `.env.example` como `.env` y pegá el token en `TELEGRAM_TOKEN`.
3. Corré `python bot.py` y mandale `/start` a tu bot: te contesta tu ID.
4. Cortalo con Ctrl+C y poné ese ID en `USUARIOS_AUTORIZADOS`.
5. Completá en el `.env` el horario de cada día.

### 2. Google Calendar

1. En [Google Cloud Console](https://console.cloud.google.com), creá un proyecto
   y habilitá **Google Calendar API**.
2. Configurá la pantalla de consentimiento OAuth como **externa** y agregá tu
   cuenta de Gmail como usuario de prueba.
3. Creá una credencial **ID de cliente de OAuth** de tipo **App de escritorio**,
   descargá el JSON y guardalo en esta carpeta como `credentials.json`.
4. Corré `python calendario.py` y aceptá el permiso en el navegador.

Mientras la app de Google esté en modo de prueba, el permiso vence a los 7 días.
Para que no pase, seguí los pasos de [Que el permiso no venza](#que-el-permiso-no-venza).

Si el permiso vence, el bot lo explica en el chat en vez de fallar. Para que además le
avise por Telegram a quien lo mantiene, poné su ID en `RESPONSABLE_ID` y su nombre en
`RESPONSABLE_NOMBRE`; esa persona tiene que haberle mandado `/start` al bot. Se arregla
repitiendo el paso 4, sin borrar `token.json` ni reiniciar el bot.

### 3. A usarlo

```
python bot.py
```

El primer audio tarda más porque descarga el modelo de Whisper.

## Que el permiso no venza

Hay que pasar la app de Google de «Prueba» a «En producción» una sola vez:

1. Entrá a [Google Auth Platform → Audience](https://console.cloud.google.com/auth/audience)
   con la cuenta dueña del proyecto y elegí el proyecto del bot arriba a la izquierda.
2. En **Publishing status** (estado de publicación), tocá **Publish app** (publicar) y
   confirmá si te lo pide. Tiene que quedar **In production** (en producción).
3. En la computadora del bot, corré `python calendario.py` y aceptá el permiso de nuevo.
   Hace falta porque el permiso que diste en modo de prueba conserva su vencimiento.
4. Google puede avisar que no verificó la app. Es la tuya: tocá **Advanced**
   (avanzado) y después **Go to (nombre de la app)**.

Los nombres están en inglés, como en la ayuda de Google; en tu consola pueden aparecer
traducidos.

No hace falta mandar la app a verificar: Google lo exceptúa para apps de menos de 100
usuarios. El permiso igual se corta si lo revocás desde tu cuenta de Google o si el bot
pasa seis meses sin usarse; en ese caso, repetí el paso 3.

Fuentes de Google: [público y estado de publicación](https://support.google.com/cloud/answer/15549945),
[cuándo no hace falta verificar](https://support.google.com/cloud/answer/13464323),
[el aviso de app sin verificar](https://developers.google.com/workspace/tasks/troubleshoot-authentication-authorization) y
[por qué vence un permiso](https://developers.google.com/identity/protocols/oauth2#expiration).

## Tests

```
python -m pytest
```

## Fichas de pacientes

Copiá `pacientes.ejemplo.csv` como `pacientes.csv` y completalo con Excel, Numbers o VS Code.
Si no existe, el bot anda igual, sin filtrar por paciente.

| Columna | Valores | Vacío = |
| --- | --- | --- |
| nombre | Nombre y apellido; en el turno puede estar incompleto | (obligatorio) |
| modalidad | presencial, online | presencial |
| zona_horaria | `Europe/Madrid`, `America/Mexico_City`... | Argentina |
| tipo | individual, pareja (dura `DURACION_PAREJA_MINUTOS`) | individual |
| frecuencia | semanal, quincenal, otra | semanal |
| disponibilidad | `lunes 9-12 / miércoles / todos 18-20`, en la hora del paciente | cualquier momento |
| flexibilidad | comodin (con 24 h de aviso), confianza, normal, fijo (nunca se mueve) | normal |
| whatsapp | Con código de país, ej. 5493511234567 | sin botón de WhatsApp |

Cuando cancelan un turno, el bot busca a quién de más tarde ese día se puede pasar al
hueco para que ella termine antes. Descarta a los fijos y a quien no pueda en ese horario,
y ordena por cuánto antes termina y después por flexibilidad.

## Liberar espacio

`.venv` se puede borrar cuando quieras y se recrea con los pasos de instalación. El modelo
de Whisper queda aparte, en `~/.cache/huggingface`.

## Privacidad

El audio se transcribe localmente y se borra enseguida, pero pasa por Telegram, y
el nombre del paciente queda en Google Calendar. Para probar, usá nombres inventados.
No subas nunca `.env`, `credentials.json`, `token.json` ni `pacientes.csv`, y no pongas
datos clínicos en la planilla.

## Limitaciones

- Encuentra al paciente por el título del evento, así que al menos una parte del nombre tiene
  que estar ahí. Si dice «Ana primera vez» y la ficha es «Ana Gómez», no los relaciona.
- Ignora los eventos de día completo: unas vacaciones cargadas así no bloquean turnos.
- Si el turno se repite todas las semanas, mueve solo esa vez.
- «A las 4», sin aclarar, se toma como las 16. Entre la 1 y las 7 asume la tarde.
- Funciona mientras la computadora esté prendida y el programa corriendo.
