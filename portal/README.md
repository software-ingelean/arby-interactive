# Portal local de soporte

Para el uso diario, consulta la [guía rápida en PDF](docs/GUIA_RAPIDA_PORTAL.pdf).

El portal vive en la Raspberry, funciona sin cargar recursos de internet y sigue
respondiendo aunque Arby esté detenido. Abre `http://IP-DE-LA-RASPBERRY:8080` desde
el celular en la misma red o `http://localhost:8080` en la pantalla local.
No está diseñado para publicarse en internet. Usa una red local de confianza:
el acceso HTTP local no cifra la clave en tránsito.

## Organización y ejecución

Todo el código exclusivo del portal está en `portal/`:

```text
portal/
├── __main__.py          # Arranque: python -m portal
├── server.py            # Django, rutas, perfiles y sesiones
├── configuration.py     # Edición de configuración administrativa
├── templates/           # Interfaz HTML
├── static/              # JavaScript y estilos
├── tests/               # Pruebas HTTP, permisos y ayudante del sistema
├── deploy/              # Ayudante, sudoers y servicio del portal
├── docs/                # Guía PDF e imágenes
└── README.md            # Esta guía
```

Ejecuta los comandos desde la raíz del repositorio, no desde `portal/`:

```bash
.venv/bin/python -m portal
.venv/bin/python -m unittest portal.tests.test_support portal.tests.test_portal_profiles
```

También puedes descubrir todas las pruebas de esta carpeta con
`.venv/bin/python -m unittest discover -s portal/tests -t .`.

Estas pruebas usan bases temporales y no necesitan acceder a la base instalada
`config/arby_settings.sqlite3` ni ejecutarse con `sudo`. Las pruebas del runner
comparten `tests/runtime_fixture.py`, que también evita consultar dispositivos
físicos. Los permisos de la instalación se conservan.

La configuración de ejecución, el lector de preferencias privadas y el puente de
telemetría siguen en `libraries/core/` porque los usa tanto el portal como Arby.
Los datos siguen en `config/` y el logotipo compartido en `assets/`; la reorganización
no los traslada. El portal comparte el entorno Python y `pyproject.toml` del proyecto.

El comando anterior, `python -m libraries.support.server`, se conserva como acceso
de compatibilidad para unidades ya instaladas. Para usar el nuevo comando con
systemd, reemplaza la plantilla del portal instalada por
`portal/deploy/systemd/arby-portal.service`, sustituye `@PROJECT_DIR@` por la raíz
absoluta del repositorio y ejecuta `sudo systemctl daemon-reload` antes de reiniciar
`arby-portal.service`. La ubicación instalada del ayudante sigue siendo
`/usr/local/libexec/arby-system.py`.

## Django, perfiles y administración

El portal usa Django 5.2 y Waitress; mantiene las rutas existentes y la base SQLite.
Arranca desde la raíz del repositorio con `.venv/bin/python -m portal`, incluido
el servicio systemd existente. Al iniciar, aplica automáticamente las migraciones de autenticación de Django
sobre `config/arby_settings.sqlite3`, conservando las tablas de preferencias y visitas.
Las sesiones usan memoria del proceso. Mantén un único proceso Waitress con sus
hilos; reiniciar el portal cierra las sesiones.

Los perfiles corresponden a los grupos de Django **Admin** y **Comercial**.
Comercial conserva acceso a resumen, visitas, demos, ajustes básicos, conexión
Wi-Fi y Bluetooth, reinicio de Arby y apagado del equipo. Admin también puede
reiniciar toda la Raspberry y gestionar configuración avanzada, dispositivos de audio,
depuración y usuarios.

En una base sin usuarios se carga `portal/fixtures/initial_users.json`:

| Usuario | Contraseña inicial | Perfil |
| --- | --- | --- |
| `admin` | `1234` | Admin |
| `comercial` | `1234` | Comercial |

El fixture contiene hashes de Django y solo se carga si la tabla de usuarios está
vacía: reiniciar no restablece claves. Si existen los hashes antiguos
`ARBY_PORTAL_PASSWORD_HASH` o `ARBY_PORTAL_COMMERCIAL_PASSWORD_HASH` durante la
creación inicial, se conservan en las cuentas respectivas. Después del primer
arranque, cambiar esas variables ya no cambia las claves de la base de datos.

Entra con usuario y clave. En **Administración → Usuarios del portal**, selecciona
una cuenta para cambiar su clave, perfil o estado; para crear otra, escribe un
usuario nuevo y una clave. Dejar la clave vacía conserva la actual. No requiere
reiniciar. Cambiar la clave o desactivar una cuenta invalida sus otras sesiones en
la siguiente petición. Siempre debe quedar al menos un administrador activo.

La sección **Administración** es la única fuente de configuración de Arby.
Incluye claves del proveedor, modelos, escucha, micrófono, voz, ojos, tira LED,
sensores y logging. La pantalla muestra un listado compacto `PARÁMETRO = valor`, agrupado por tema
como el antiguo `.env`. El botón **?** de cada fila abre su explicación, unidades,
límites y valor predeterminado. En esa ayuda también puedes restablecer el valor o
borrar una clave; luego guarda los cambios.

### Migración desde .env

El primer arranque de Arby o la primera consulta de configuración/estado al portal
importa una sola vez los valores del `.env` instalado. Se conservan los ajustes
existentes del portal y se importan los que faltan. Si la lectura o validación
falla, la importación no se marca como completada y se puede reintentar al corregir
el problema. El archivo original no se modifica ni elimina.

Después de la importación, `.env` y las variables del proceso dejan de configurar
Arby. No es necesario conservar el archivo para arrancar. En instalaciones nuevas
no necesitas crearlo. **Restablecer valor predeterminado** recupera el valor de
fábrica; **Borrar clave guardada** elimina esa clave, sin recuperarla del `.env`.
Los campos sin modificar conservan su valor.

Si el usuario del portal no puede leer el archivo antiguo, el ayudante consulta
el `WorkingDirectory` de la unidad fija `arby.service` para realizar la importación.
No acepta rutas del navegador. Actualiza el ayudante si tu instalación es anterior:

```bash
sudo install -o root -g root -m 644 portal/deploy/arby-system.py /usr/local/libexec/arby-system.py
sudo systemctl restart arby-portal.service
```

### Guardar y aplicar

**Guardar y aplicar** guarda los valores y solicita el reinicio de Arby en una sola
acción. Si Arby está conversando, pide confirmación antes de guardar. Si falla el
guardado, no reinicia; si falla el reinicio, los valores quedan guardados para reintentar. Mantén entrada **Voz** para el servicio sin escritorio.
La captura requiere **Habilitar micrófono**; la voz de salida se controla por
**Silenciar voz de Arby**. Las frases periódicas se ajustan en Experiencia.

Los controles se guardan en `support_settings` dentro de
`config/arby_settings.sqlite3`; claves y preferencias adicionales se guardan en
`config/portal_environment.json` con permisos `0600`. El proceso root puede leerlo;
cuando crea este archivo en una instalación con usuario `arby-portal`, le asigna
ese propietario para que el portal también pueda gestionarlo. Las claves nunca se
devuelven al navegador ni se guardan en SQLite. Respalda ambos archivos y conserva
sus permisos al mover la instalación. Las cuentas del portal se guardan en las tablas de autenticación de Django
en SQLite y no se importan desde el `.env` del proyecto.

**Sensor infrarrojo.** En Administración → Escucha y activación habilita
«Activar conversación por proximidad» con entrada Voz y micrófono habilitado.
Guarda los cambios y reinicia Arby. Las configuraciones anteriores
`push_to_talk` / `ARBY_PUSH_TO_TALK` se importan como `proximity_sensor`.

El sensor envía por UDP a `IP-DE-ARBY:5005` un `1` al detectar una persona y un
`0` al alejarse. Se aceptan texto y bytes binarios `0x01` / `0x00`.
Arby toma el último valor válido como el estado del sensor hasta que recibe un
cambio. El ESP puede enviar cada cambio o publicar el estado periódicamente. Cada paquete recibido se registra
como `Paquete UDP recibido del sensor`, incluyendo IP y puerto de origen,
contenido literal (`payload`), hexadecimal (`payload_hex`), último estado recibido
(`reported`), estado confirmado (`confirmed`) y segundos acumulados en el estado
anterior (`state_seconds`). Estos estados se muestran antes de procesar el paquete;
los mensajes de presencia y ausencia confirmadas indican cuándo se aplica el cambio.

- Con **1 segundo** continuo en `1`, Arby saluda e invita a hablar. Usa 36 frases
  en orden aleatorio y recorre todas antes de repetir. Después del saludo y de
  la pausa contra eco, empieza a escuchar.
- Con **5 segundos** continuos en `0`, cierra la conversación y vuelve a esperar
  otro acercamiento. Si Arby está hablando, termina de reproducir su respuesta.
  Si vuelve un `1` dentro de ese margen, sigue escuchando o respondiendo en
  la misma conversación.

Puedes ajustar ambos tiempos en la misma sección del portal. Las variables
equivalentes para la importación inicial son `ARBY_PROXIMITY_ENTER_SECONDS` y
`ARBY_PROXIMITY_EXIT_SECONDS`. Con activación por voz, decir «Arby» abre la
conversación y se aplica la ventana de escucha de 60 segundos.

En cualquiera de los dos modos de voz, di **«Cancela la conversación»**
mientras Arby escucha para cerrar la sesión en ese momento. Con el sensor
activo, Arby espera una ausencia y un nuevo acercamiento antes de saludar
otra vez. Si el ESP32 se apaga sin enviar un `0`, Arby conserva el último
estado UDP recibido.

Arby reproduce un sonido local cuando termina una charla de voz por ausencia,
por inactividad o por el comando de cancelación. Si hay una respuesta en curso,
el sonido se reproduce al terminar esa respuesta.

Arby responde por UDP a la **IP del sensor que envió el último estado**,
siempre al puerto **5006**, con texto ASCII:

- `1`: conversación activa (incluye escucha, consulta al modelo y reproducción).
- `0`: conversación cerrada por ausencia confirmada o al cerrar el micrófono.

El ESP debe escuchar UDP en 5006 y puede usar ese estado para encender o apagar
el indicador. Los paquetes repetidos de presencia o ausencia conservan el
tiempo acumulado del estado.
El puerto de origen del ESP no necesita ser 5006. Las respuestas de Arby son
avisos UDP por cambio de estado, sin confirmación ni reintento; el indicador
debe comenzar apagado al arrancar.

En **Administración → Escucha y activación**, introduce la IPv4 del ESP32 y la
distancia de detección en centímetros (hasta un decimal). Al guardar, el portal
envía un datagrama JSON UTF-8 a `IP-DEL-ESP32:5007`. Por ejemplo, para
`125.5 cm` envía `{"umbral":1255}`, con un entero en milímetros. Tras guardar
el umbral en flash, o comprobar que ya estaba guardado, el ESP32 responde
con `{"mensaje":"ok"}` **desde su puerto 5007 a la IP y el puerto de origen
del datagrama recibido**. El portal espera hasta un segundo y confirma solo
si recibe del ESP32 un JSON con el campo `mensaje` igual a `"ok"`. Si falla
la escritura, el ESP32 omite la confirmación.
El portal indica si recibió la confirmación. Si falta, puedes volver a pulsar
**Guardar y aplicar** para reenviar la distancia. Los tiempos de presencia y
ausencia se aplican al reiniciar Arby. La distancia confirmada se aplica en el
ESP32 en el momento.

En el firmware Arduino del ESP32, incorpora
[`arby_distance_config.h`](../firmware/esp32/arby_distance_config.h):

1. Declara `ArbyDistanceConfig distanceConfig;` junto a tus objetos UDP.
2. Tras conectar el Wi-Fi, llama a
   `distanceConfig.begin(arbyIp, defaultDistanceMm)`, pasando la IPv4 de la
   Raspberry y el umbral original de tu sensor en milímetros. Devuelve si
   pudo abrir la configuración y el puerto. Al iniciar recupera el umbral de NVS.
3. Llama a `distanceConfig.poll()` desde `loop()` y usa
   `distanceConfig.millimeters()` como umbral al evaluar la medición. Sigue
   enviando el estado de presencia a Arby por el puerto 5005.

Si borras la distancia del portal, el ESP32 conserva el último umbral confirmado.

Para actualizar desde Flask, respalda `config`, instala las nuevas dependencias
y reinicia los servicios desde el checkout actualizado de la Raspberry:

```bash
uv sync --inexact --extra support --extra voice --extra led
sudo systemctl restart arby-portal.service arby.service
```

Conserva los extras que use tu instalación y `--inexact` para no retirar bindings
locales como `rgbmatrix`. La unidad conserva su compatibilidad; para consultar `.env` protegido, actualiza
el ayudante como se indica arriba. El primer arranque crea las dos cuentas iniciales si no hay usuarios. Recarga el navegador. Comprueba que
comercial puede gestionar Conexión (Wi-Fi y Bluetooth), pero no puede acceder a Administración ni acciones de la Raspberry,
y que admin conserva la configuración instalada. La migración del portal no cambia
el comportamiento síncrono de las operaciones existentes de red y Bluetooth.

## Direcciones de esta instalación

- `http://100.101.87.24:8080`: desde dispositivos con acceso a esa red.
- `http://10.42.0.1:8080`: conectado a la red Arby-Soporte.
- `http://localhost:8080`: desde la propia Raspberry.

Usa `ARBY_PORTAL_HOST=0.0.0.0` y `ARBY_PORTAL_PORT=8080` para que el
servicio escuche en todas las interfaces IPv4. La disponibilidad de cada
IP depende de que su interfaz esté activa y el dispositivo tenga acceso a esa red.

## Qué incluye

- Estado actualizado cada tres segundos: Arby, Trill, micrófono, altavoz, ojos y tira.
- Vistas separadas: Resumen, Audio, Experiencia, Pruebas, Conexión y Equipo.
- Selector de micrófono y altavoz predeterminados, canal de entrada y medidor de nivel.
- Modo oficina/evento, tiempos, silencio de voz, velocidad, ganancia y brillo.
- Saludo, invitación, prueba de sonido, cuatro expresiones y tres colores de tira;
  cancelación de la demostración sin cancelar conversaciones. Observación de actividad
  del micrófono y último toque Trill, sin grabar audio ni conversaciones.
- Redes Wi-Fi mediante NetworkManager y `wlan0`; reinicio de Arby y Raspberry,
  y apagado del sistema con confirmación.
- Conserva el hotspot instalado en `wlan1`; no cambia su perfil ni el controlador USB.

«Funcionando» en luces confirma inicialización y ejecución sin error conocido;
la comprobación visual corresponde al operador. En audio, se informa «Sin
comprobar» hasta completar reproducción sin error, y el operador debe confirmar
que se escucha. Con el proceso detenido o el estado de más de ocho segundos,
los componentes dejan de mostrarse como operativos.

«Guardar y aplicar» guarda los ajustes y reinicia Arby para activarlos.
Si hay una conversación activa, solicita confirmación antes de continuar.
Sin una selección de audio por identidad, se usan los dispositivos configurados
en Administración. Restablecer un campo recupera el valor predeterminado de Arby.

## Acceder por todas las IP locales (puerto 8080)

El servicio de este repositorio carga `/etc/arby/portal.env`. En la Raspberry,
edita ese archivo y deja una sola definición de
cada variable:

```bash
sudo nano /etc/arby/portal.env
```

```text
ARBY_PORTAL_HOST=0.0.0.0
ARBY_PORTAL_PORT=8080
```

Aplica y comprueba:

```bash
sudo systemctl restart arby-portal.service
sudo systemctl status arby-portal.service --no-pager
sudo ss -ltnp 'sport = :8080'
hostname -I
```

La escucha debe aparecer como `0.0.0.0:8080`. Abre `http://127.0.0.1:8080`
en la Raspberry o `http://IP-DE-LA-RASPBERRY:8080` desde otro equipo con acceso
a esa red. Cada dirección IPv4 de la Raspberry puede servir el portal, según
las rutas y el firewall. `0.0.0.0` es la dirección de escucha, no la URL para
el navegador; esta configuración no habilita escucha en IPv6.

Cambiar únicamente `portal.env` requiere reiniciar el servicio; no requiere
`daemon-reload`. Si cambias el archivo `.service`, ejecuta antes
`sudo systemctl daemon-reload`. Si la instalación usa otra unidad, consulta
`sudo systemctl cat arby-portal.service` para identificar su `EnvironmentFile`.
El puerto predeterminado del código es 8080; esta guía lo configura explícitamente.

## Selección estable de audio

En **Audio y dispositivos**, pulsa «Buscar dispositivos», elige la entrada y la
salida y guarda. Los selectores muestran hardware ALSA físico sin abrirlo, así
que siguen funcionando cuando el servicio Arby está detenido. Las salidas sin
captura nunca se ofrecen como micrófono. La detección utiliza `/proc/asound/pcm`
y sysfs, sin permisos de administrador ni paquetes nuevos.

Se guardan controlador, modelo, USB VID/PID, número de serie si existe, puerto y
canal PCM en `support_audio_settings`. No se guarda el índice de tarjeta ALSA ni
el índice PortAudio. Al arrancar se busca la identidad y se resuelve el índice
actual de entrada o la ruta ALSA actual para salida:

- Con número de serie, se exige esa unidad aunque se conecte a otro puerto.
- Sin serie, se prefiere el mismo puerto; si cambió, solo se acepta una coincidencia
  única de modelo/controlador. Dos unidades ambiguas requieren nueva selección.
- No basta con el controlador: varios adaptadores distintos usan `snd-usb-audio`.
- Si falta el predeterminado, el panel lo indica y Arby no cambia silenciosamente a
  otro dispositivo. El servicio puede reintentar su arranque hasta que vuelva.
- Elegir «Usar dispositivo de Administración» usa el dispositivo guardado en Administración para ese rol.
- La resolución se hace al iniciar Arby. Después de cambiar o reconectar hardware,
  usa «Guardar y aplicar»; no se reabre el micrófono en medio de una frase.

El indicador de nivel es RMS de la entrada S32 normalizada y del canal seleccionado;
se actualiza con la telemetría, sin guardar muestras. No mide el volumen del altavoz.
Las demos se ejecutan con la configuración aplicada; los cambios guardados siguen
pendientes hasta reiniciar. Los colores de prueba pueden afectar también el color
de los ojos porque comparten la salida visual de Arby.

## Actualizar una instalación existente

Desde el checkout actualizado en la Raspberry, conserva módulos locales como
`rgbmatrix` usando `--inexact` si necesitas sincronizar dependencias. La migración a Django requiere actualizar el extra `support`, como se indica arriba. Reinstala el ayudante para habilitar el apagado:

```bash
cd ~/arby-interactive
sudo install -o root -g root -m 644 portal/deploy/arby-system.py /usr/local/libexec/arby-system.py
sudo systemctl restart arby-portal.service arby.service
```

La regla sudoers no cambia. Comprueba que los servicios instalados incluyan
`Group=arby-support` y `UMask=0007`, como las plantillas actuales; `git pull` no
actualiza las copias de `/etc/systemd/system`. La tabla de preferencias
se crea automáticamente al iniciar el portal o la telemetría; los ajustes existentes
se conservan. Recarga el navegador para obtener las nuevas vistas. Prueba el apagado
solo cuando puedas volver a encender físicamente la Raspberry.

### SQLite: `attempt to write a readonly database`

Arby y el portal escriben en la misma base con usuarios distintos. Ambos servicios
deben usar `Group=arby-support` y `UMask=0007`; `config` debe tener grupo
`arby-support` y modo `2770`. La base **y sus archivos auxiliares** deben permitir
escritura al grupo. Una lectura también puede fallar si SQLite necesita recuperar
un journal dejado por una interrupción. No borres la base ni los archivos
`-journal`, `-wal` o `-shm`.

Para reparar una instalación existente, detén también cualquier ejecución manual
de Arby y ejecuta desde el checkout:

```bash
sudo systemctl stop arby.service arby-portal.service
sudo sh portal/deploy/repair-database-permissions.sh
sudo systemctl edit arby.service
```

En el editor agrega este bloque (conserva cualquier configuración previa):

```ini
[Service]
Group=arby-support
UMask=0007
```

Repite `sudo systemctl edit arby-portal.service` con el mismo bloque. Comprueba
además que el portal permita escribir en la ruta absoluta de `config` mediante
`ReadWritePaths`, como en su plantilla. Después:

```bash
sudo systemctl daemon-reload
sudo systemctl restart arby.service arby-portal.service
sudo systemctl status arby.service arby-portal.service
sudo journalctl -u arby-portal.service -n 50 --no-pager
```

El script conserva los datos y solo cambia el grupo y los permisos del directorio,
la base y los auxiliares existentes. Si el error continúa, inspecciona
`sudo systemctl cat arby.service arby-portal.service`, `namei -l
config/arby_settings.sqlite3` y `findmnt -T config`: una restricción de systemd o
un sistema de archivos montado en solo lectura también puede impedir escribir.
Para ejecuciones manuales como root que compartan esta base, usa
`sudo sh -c 'umask 0007; exec .venv/bin/python run_arby.py'` desde el proyecto,
de modo que los auxiliares nuevos permitan escritura al grupo heredado de `config`.

## Instalación en Raspberry Pi OS

Se necesitan `systemd`, `sudo` y NetworkManager (`nmcli`). Los ejemplos asumen
`/home/arley/arby-interactive`: **sustituye esa ruta por el checkout real**, accesible en lectura
y ejecución al usuario `arby-portal`, incluidos sus directorios padres. Los ejemplos
no trasladan el proyecto ni cambian tu configuración de hardware.

1. Instala el extra desde la raíz del proyecto, conservando los extras de hardware
   que ya uses: `uv sync --inexact --extra support --extra voice --extra led`.
   Usa `--inexact` para conservar módulos instalados localmente, como el binding
   personalizado `rgbmatrix`, que no está declarado en `pyproject.toml`.
   Si ya se eliminó, reinstálalo desde tu checkout local siguiendo
   [la guía de matrices](../docs/MATRIZ_OE_GPIO5.md), conservando el mapeo personalizado.
2. Crea la cuenta y prepara el directorio compartido. Detén previamente cualquier
   ejecución manual de Arby para evitar dos procesos usando el mismo hardware.

```bash
sudo groupadd --system arby-support
sudo useradd --system --gid arby-support --no-create-home --shell /usr/sbin/nologin arby-portal
sudo install -d -o root -g arby-support -m 2770 /home/arley/arby-interactive/config
sudo chgrp arby-support /home/arley/arby-interactive/config/arby_settings.sqlite3
sudo chmod 660 /home/arley/arby-interactive/config/arby_settings.sqlite3
```

Los dos últimos comandos solo aplican si la base ya existe. Si aún no existe,
el portal la creará con el grupo compartido. El `.env` antiguo solo se usa durante
la migración; no cambies sus permisos para dar acceso al portal. El ayudante puede
leerlo durante esa importación.
Las credenciales del portal se configuran aparte.

3. Crea `/etc/arby/portal.env` con propietario `root:arby-support` y modo `0640`:

```text
ARBY_PORTAL_HOST=0.0.0.0
ARBY_PORTAL_PORT=8080
```

El primer arranque crea las cuentas iniciales descritas arriba. Puedes gestionar
sus claves desde Administración. El servidor limita intentos de acceso y protege
acciones con una sesión y token CSRF. Las sesiones caducan tras cuatro horas sin
uso y también al reiniciar el portal.

4. Instala el ayudante privilegiado. **Debe ser una copia propiedad de root**,
   nunca un enlace a un archivo modificable por el servidor web.

```bash
sudo install -d -o root -g root -m 755 /usr/local/libexec
sudo install -o root -g root -m 644 portal/deploy/arby-system.py /usr/local/libexec/arby-system.py
sudo visudo -cf portal/deploy/arby-portal.sudoers
sudo install -o root -g root -m 440 portal/deploy/arby-portal.sudoers /etc/sudoers.d/arby-portal
```

El ayudante solo admite consultar red, conectar `wlan0`, reiniciar `arby.service`
y programar un reinicio o apagado del equipo. No ejecuta shell ni acepta nombres de
servicios o interfaces elegidos por el navegador. La contraseña Wi-Fi viaja por
stdin y por un archivo temporal privado; no aparece en argumentos de procesos.
NetworkManager conserva la conexión para próximos arranques.

5. Copia `portal/deploy/systemd/arby-portal.service` y `deploy/systemd/arby.service`
   a `/etc/systemd/system/` y reemplaza
   **todas** las apariciones de `@PROJECT_DIR@` por la ruta absoluta del proyecto.
   Las plantillas requieren una ruta sin espacios. Si ya tienes un servicio Arby,
   adapta el existente en lugar de iniciar otro proceso paralelo.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now arby-portal.service arby.service
sudo systemctl status arby-portal.service arby.service
```

El servicio Arby conserva root por el hardware, como el arranque documentado del
proyecto. El portal usa una cuenta restringida y solo puede escribir en `config`.
El servicio Arby está pensado para el perfil `ARBY_INPUT_MODE=voice` y ojos físicos
o `none`; la consola de texto y la ventana de previsualización requieren sesión
interactiva y no se deben usar como perfil de feria sin escritorio.

## Ejecución manual y desarrollo

Instala `uv sync --inexact --extra support` y ejecuta `.venv/bin/python -m portal`.
Para publicar el estado del proceso manual usa `ARBY_SUPPORT=true
.venv/bin/python run_arby.py` en una sola línea, con los permisos habituales del
hardware. El portal no inicia otro proceso de Arby por su cuenta. Sin instalar
el ayudante y los servicios, red y reinicios devolverán un error explicativo;
el resto del panel puede probarse localmente.

La base usa tablas separadas para ajustes, instantánea y comandos, sin guardar
secretos ni frases de visitantes. Las solicitudes de prueba caducan a los treinta
segundos y se limpian después de un día. La telemetría se limita a una escritura
por segundo y sus fallos no detienen la conversación. El portal no consume la
cola de eventos de consola.

## Comprobación en la feria

1. Abre el panel en celular y pantalla local; verifica acceso con y sin clave.
2. Comprueba micrófono hablando y Trill tocando cada zona; mira el estado físico.
3. Ejecuta las pruebas de sonido y ojos con Arby libre y verifica el resultado.
4. Guarda un intervalo nuevo: no debe cambiar nada hasta aplicar y reiniciar.
5. Reinicia Arby: el portal debe seguir abierto y recuperar un estado reciente.
6. Prueba cambio de Wi-Fi y reinicio completo con acceso SSH alternativo disponible.

Diagnóstico por SSH: `journalctl -u arby -u arby-portal -n 80`.
El portal no expone esos registros porque pueden contener conversaciones.
Si falta NetworkManager o hay problemas de permisos, el panel sigue disponible
y muestra el fallo de la acción. No cambies la red de la Raspberry automáticamente
al instalar este portal.

## Redes Wi-Fi guardadas en Conexión

**Buscar redes** muestra las redes disponibles de `wlan0`, separadas entre
**Redes guardadas disponibles** y **Otras redes disponibles**. La lista indica
la red conectada, la intensidad de señal y la seguridad. El desplegable **Redes
Wi-Fi guardadas** también enumera las redes conocidas que están fuera de alcance.

Para una red conocida, **Conectar con la red guardada** activa su perfil de
NetworkManager por UUID en `wlan0`, sin pedir ni consultar la contraseña. La
coincidencia usa el SSID real del perfil, aunque su nombre sea distinto. Se
excluyen perfiles de punto de acceso y los ligados a otras interfaces como
`wlan1`. Las contraseñas guardadas no se envían al navegador.

Solo las redes nuevas protegidas muestran el campo de contraseña; las abiertas
no lo necesitan. Las conexiones nuevas se guardan mediante NetworkManager. Los
perfiles guardados deben tener credenciales utilizables por el servicio del
sistema; los que dependen del llavero de una sesión de escritorio pueden requerir
configuración por SSH. Si un perfil desaparece mientras el portal está abierto,
se solicita actualizar la búsqueda.

Después de actualizar el código, reinstala el helper y reinicia el portal:

```bash
sudo install -o root -g root -m 644 portal/deploy/arby-system.py /usr/local/libexec/arby-system.py
sudo systemctl restart arby-portal.service
```

## Ajustes guardados y frases periódicas

**Guardar y aplicar** escribe en `config/arby_settings.sqlite3`, dentro del proyecto.
Los ajustes de audio, comportamiento, voz e iluminación sobreviven al cierre del
navegador, al reinicio de los servicios y al apagado de la Raspberry. El mismo botón reinicia Arby para cargar esos ajustes. No elimines esta base
de datos al actualizar el proyecto; portal y Arby deben usar el mismo checkout.

En **Experiencia → Comportamiento**, desmarca **Responder a los toques**
para detener la lectura y las reacciones táctiles. Pulsa **Guardar y aplicar**. Con la opción desactivada no se inicializa el lector
Trill. La preferencia se conserva tras apagar el equipo y prevalece sobre
la preferencia **Habilitar sensor táctil Trill** del portal. Para reactivar los sensores, marca la opción, guarda y aplica.

En **Experiencia → Comportamiento**, **Activar frases periódicas** permite
habilitar o deshabilitar las frases en ambos modos. Los campos mínimo y máximo
controlan el tiempo de espera aleatorio, en segundos, desde que Arby queda libre
o termina la frase anterior. Los gestos periódicos siguen siendo exclusivos del
modo evento. Guarda y aplica los cambios. Las instalaciones anteriores conservan
sus intervalos y comienzan con las frases habilitadas, como antes.

## Salida de audio Bluetooth

Conecta el altavoz o los audífonos en **Conexión → Bluetooth** y después abre
**Audio → Buscar dispositivos**. La lista incluye salidas Bluetooth expuestas por
BlueALSA (`bluealsa-aplay -L`) y PulseAudio/PipeWire (`pactl --format=json list sinks`).
Selecciona la salida, guarda y aplica. La preferencia conserva la dirección del
dispositivo; no se guarda un índice de tarjeta ALSA. La recuperación del jack se
desactiva cuando se selecciona una salida Bluetooth.

BlueZ por sí solo no proporciona un dispositivo de reproducción. Debe estar
configurado BlueALSA o PulseAudio/PipeWire con soporte Bluetooth. Ambos servicios
(portal y Arby) necesitan acceso al mismo servidor de audio. Un servidor de la
sesión de escritorio puede no ser accesible desde `arby-portal` o desde el servicio
Arby; en ese caso revisa sus permisos y entorno, o usa BlueALSA accesible desde el
servicio. No se cambia automáticamente el audio del escritorio.

La preferencia persiste aunque el altavoz esté apagado. La conexión inalámbrica
puede requerir reconectar el dispositivo después del arranque. Si el dispositivo
no está disponible, Arby lo informa y no cambia a otro altavoz. Esta integración
agrega salidas Bluetooth; la captura sigue usando entradas físicas ALSA.

## Bluetooth desde el portal

El panel **Bluetooth**, dentro de **Conexión**, consulta el adaptador de la Raspberry, busca dispositivos
(encendiendo el adaptador), empareja sin PIN, conecta y desconecta. Las acciones
requieren la sesión de soporte y protección CSRF. Los dispositivos que requieren
introducir o confirmar un PIN deben emparejarse previamente por SSH con
`bluetoothctl`. La conexión no cambia automáticamente la selección de audio de Arby.

La lista muestra el nombre anunciado por el dispositivo y consulta su nombre o alias
si BlueZ devuelve una dirección como etiqueta. La MAC queda en **Identificador del
dispositivo**, un detalle desplegable. Los dispositivos sin nombre se omiten de la
lista de conexión; el panel indica cuántos se omitieron. Activa el modo de
emparejamiento y vuelve a buscar si falta el tuyo. Un equipo ya conectado permanece
visible aunque no anuncie nombre, para permitir desconectarlo.

En la Raspberry instala BlueZ y actualiza el helper después de traer estos cambios:

```bash
sudo apt install bluez
sudo systemctl enable --now bluetooth
sudo install -o root -g root -m 644 portal/deploy/arby-system.py /usr/local/libexec/arby-system.py
```

Reinicia el portal (o vuelve a ejecutar el comando de desarrollo) y abre la sección
**Conexión**, donde aparece el panel Bluetooth. El helper requiere los permisos sudo configurados en esta guía; iniciar
solo Django no concede acceso al Bluetooth. Si usas otra cuenta para desarrollo,
las reglas de `arby-portal` no se aplican a esa cuenta.

Si el portal muestra «Acción no disponible», comprueba desde el checkout en la
Raspberry que el helper instalado y sus permisos corresponden a esta versión:

```bash
sudo systemctl status bluetooth --no-pager
sudo -u arby-portal sudo -n /usr/bin/python3 -I /usr/local/libexec/arby-system.py <<<'{"action":"bluetooth"}'
sudo -u arby-portal sudo -n /usr/bin/python3 -I /usr/local/libexec/arby-system.py <<<'{"action":"bluetooth_scan"}'
```

Las dos últimas órdenes deben devolver JSON. Si sudo rechaza la ejecución, revisa
`portal/deploy/arby-portal.sudoers`. Si falta el helper, reinstálalo con el comando anterior.
Esta versión reserva `bluetoothctl --timeout` para el escaneo: usarlo también en
las consultas y conexiones fuerza esperas completas y puede agotar el plazo HTTP.
Después de actualizar el helper y el código, ejecuta
`sudo systemctl restart arby-portal.service`.

Implementación basada en los comandos de [BlueZ bluetoothctl](https://kernel.googlesource.com/pub/scm/bluetooth/bluez.git/+/a93047cd044fb17d687f43bef95289ec834876b2/doc/bluetoothctl.rst).

## Depuración

Con `ARBY_SUPPORT=true`, abre **Depuración** en el menú del portal. Tras
actualizar el código, reinicia Arby y recarga el navegador. La vista incluye:

- Esquema de entradas → cola → modelo → voz, ojos y luces → espera.
- Etapa actual y tiempo transcurrido, con ubicación en el código y pila
  muestreada de los hilos de conversación, captura y reconocimiento.
- Toques Trill con zona, canal, intensidad y reacción aceptada u omitida;
  liberaciones del sensor, inicio de voz y finalización del reconocimiento.
- Cambios de pausa de captura, modo de escucha, pérdidas de bloques de audio,
  solicitudes recibidas, completadas, interrumpidas y fallidas.
- Últimos 250 eventos con filtro de texto y pausa de visualización. El historial
  se reemplaza al reiniciar Arby y no guarda preguntas, respuestas ni audio.

El proceso publica aproximadamente cada segundo; el navegador consulta cada
3 segundos. Tras 8 segundos sin publicación se indica pérdida de actualizaciones:
puede significar proceso detenido o bloqueo del bucle principal. La última pila
recibida es histórica en ese caso. Las etapas de inicialización y consulta al
modelo se marcan prolongadas tras 60 segundos; reproducción y ejecución general,
tras 120 segundos. Son indicios para investigar, no un diagnóstico definitivo.
Esperar solicitudes sin trabajo pendiente es normal y no dispara esa alerta.

La consola conserva respuestas y errores. Los mensajes habituales del pipeline
de voz pasan al nivel DEBUG de Python; las advertencias de captura y errores de
reconocimiento permanecen visibles.

**Diagnóstico del proceso:** Arby registra automáticamente en `logs/arby.log`
(relativo al proyecto) y en stderr, con fecha, nivel e hilo. Conserva tres archivos
rotados de hasta 5 MB además del actual. Puedes cambiar la ruta con `ARBY_LOG_FILE`.
Para seguirlo: `tail -F logs/arby.log`; instalado como servicio:
`sudo journalctl -u arby -f`. Si el archivo no se puede abrir, el error aparece en
consola y el proceso continúa registrando allí.

Al confirmar presencia deben aparecer `Presencia confirmada por UDP`,
`[PROXIMIDAD] Presencia recibida; invitando a hablar.`,
`[VAD] Inicio de voz`, `[VAD] Fin de voz` y `[GOOGLE] Reconocimiento completado`,
seguidos de las etapas de consulta y reproducción. Los paquetes que no contienen
`1`, `0` o los bytes `0x01`, `0x00` se registran como ignorados, sin guardar su contenido.

Usa `ARBY_LOG_LEVEL=WARNING` para mostrar solo advertencias y errores, o
`ARBY_LOG_LEVEL=OFF` para desactivar el logging de Arby (consola y archivo).
Configura el nivel en **Administración → Diagnóstico y soporte** y reinicia Arby. La salida directa de otras librerías
o del servicio puede seguir apareciendo en journal.

## Volumen de Arby

En **Audio y dispositivos → Altavoz**, Admin y Comercial pueden ajustar el volumen
entre 0 y 100 % con la barra o los botones − y + (pasos de 10 puntos).
El cambio se aplica inmediatamente al altavoz seleccionado. Pulsa **Guardar y aplicar**
para conservarlo al reiniciar. La velocidad de voz está en **Experiencia → Voz**.
Los nombres cortos identifican las conexiones USB, Bluetooth, jack y HDMI; los
controladores, puertos y direcciones aparecen en **Detalles de los dispositivos**.

Las tarjetas físicas usan su control ALSA con la escala perceptual de `alsamixer`
(`amixer -M`), aunque PipeWire también publique esa tarjeta. Bluetooth usa su sink
de PulseAudio/PipeWire. Después de escribir se consulta el nivel real: el portal
muestra el valor confirmado, incluidos redondeos del hardware, canales distintos y
silencio. También consulta el nivel al abrir el panel, cambiar de altavoz y actualizar
el inventario, para reflejar cambios hechos desde otro mezclador. Un error de lectura
se muestra como volumen sin confirmar, sin afirmar que el valor solicitado se aplicó.
Nunca modifica la salida predeterminada como sustituto de
un altavoz desconectado. El servicio del portal necesita acceso al servidor de audio
o al mezclador ALSA; los errores se muestran junto a la barra. Cambia el volumen de
esa salida, incluido el audio de otras aplicaciones que la usen. Al iniciar Arby se
restaura el nivel guardado y se evita atenuar el audio dos veces. Si no hay mezclador
accesible, Arby conserva el volumen de reproducción por software; el ajuste inmediato
del portal informa del error. 0 % silencia la salida.

## Contexto y frases por evento

En **Contexto y frases**, Admin y Comercial pueden crear perfiles con un nombre,
orientación para Arby, contexto público, saludos de bienvenida y frases periódicas.
La lista incluye un borrador inicial de Toco Madera. **Nuevo evento** permite preparar
otro sin perder los anteriores.

Puedes escribir o ampliar el contexto y añadir archivos UTF-8 `.txt` o `.md`.
El texto se añade al editor para revisarlo antes de guardar; el contexto combinado
admite hasta 24 000 caracteres. Para PDF y Word, copia el texto al editor.
Los saludos y frases se escriben uno por línea: hasta 50 por grupo y 500 caracteres
por frase. Se necesita al menos un saludo; dejar las frases periódicas vacías las
suprime para ese perfil. Los intervalos y la opción de hablar periódicamente siguen
en **Experiencia**. Los saludos se usan cuando está habilitada la bienvenida de voz
por modo evento o sensor de proximidad. Las reacciones táctiles conservan sus frases.

**Guardar borrador** conserva el perfil sin modificar el contenido que Arby usa.
**Activar evento** publica una copia y reinicia Arby; si está conversando,
el portal pide confirmar la interrupción. Editar después ese borrador no altera la
copia publicada hasta volver a activarla. La selección no cambia el modo oficina/evento.
**Volver al contenido instalado** restaura el comportamiento original y conserva
los borradores. El indicador distingue el perfil seleccionado del confirmado por
el proceso de Arby. Si falla el reinicio, la publicación queda pendiente y se puede
reintentar con el mismo botón.

El contexto del perfil se incorpora completo como referencia para las respuestas,
sin modificar el Markdown base ni reconstruir FAISS. En modo evento, un perfil
publicado sustituye las instrucciones y documentos específicos de Toco Madera;
el conocimiento público general de Arby sigue disponible. Los perfiles y la copia
publicada se guardan en `support_content`, dentro de la base SQLite compartida;
solo publicar o restaurar cambia la revisión de configuración. Las frases nuevas
se sintetizan con la voz configurada si no tienen una grabación local disponible.

### Editar también el contexto base

En **Contexto y frases → Contexto base compartido** se pueden editar todos los
textos de contexto que antes estaban fijados en archivos o en el código:
identidad y comportamiento de oficina, forma de conversar, instrucciones de evento
con y sin perfil, aclaraciones, conocimiento completo, ficha del lugar y carta.
Los apartados empiezan con su texto instalado, no con campos vacíos. Cada etiqueta
indica en qué modo se utiliza. El formato JSON de respuesta, la paleta y la
coordinación de voz y expresiones siguen siendo responsabilidad de la aplicación.

**Guardar borrador base** no altera lo publicado. **Aplicar cambios** publica
una copia y reinicia Arby. **Restaurar base instalada** despublica la personalización
sin borrar el borrador ni cambiar el perfil de evento seleccionado. **Usar solo la
base** desactiva el perfil de evento y conserva la base compartida publicada.

El editor de conocimiento admite hasta 200 000 caracteres y mantiene el formato
original con exactamente un bloque A seguido de un bloque B. Se validan los bloques
y las fichas antes de guardar. También se pueden añadir documentos `.txt` o `.md`
a cualquier apartado. Para modificar o eliminar contenido, edita directamente el texto.
Las fichas con identificador de trabajador se reservan a oficina; las demás fichas
de la base publicada están disponibles como referencias en evento.

Al arrancar, el conocimiento publicado se carga en lugar del documento instalado.
Si cambió, se genera y reutiliza un índice FAISS en `config/knowledge/<sha256>/`.
La primera preparación puede tardar; ocurre en Arby, sin bloquear una petición del
portal. Los archivos originales se conservan para restaurar. La base personalizada
se guarda en `support_base_content` de SQLite, con borrador y publicación separados.

Los textos iniciales de identidad, conversación y evento están en
`libraries/bot/content_defaults.json`. Son datos de inicio y restauración que el
portal muestra en sus editores; ya no son constantes de contexto en `arby_bot.py`.
Cuando hay una base completa publicada, el bot usa esa copia sin leer estos valores
iniciales. En el bot queda el contrato técnico de salida para segmentos, emociones
y colores.

La vista separa **Base de Arby** y **Perfiles de evento**. La base abre en
**Conocimiento** y muestra un solo editor a la vez; el menú lateral permite
cambiar de apartado sin perder lo escrito. Importar documentos y restaurar
contenido son opciones desplegables. Las acciones de guardar y aplicar aparecen
junto al estado del borrador, con una distribución adaptada a pantallas pequeñas.

## Guardado general

**Guardar todo y aplicar** reúne los cambios pendientes de Sonido, Experiencia,
Administración, Base de Arby y el perfil de evento editado. Se puede usar desde
cualquiera de esas pantallas, sin guardar primero otra. La barra general enumera
los apartados pendientes. Los cambios explícitos de Administración prevalecen
sobre los controles básicos coincidentes.

Se guardan los borradores, se publica la base modificada, se activa el perfil
editado y se solicita un único reinicio de Arby. Si se elige restaurar la base o
usar solo la base, se conservan primero los demás borradores y se respeta esa
selección. **Guardar todo sin aplicar** guarda los mismos apartados, pero no
publica contexto ni reinicia; quedan pendientes para el próximo guardado general.
Las operaciones de usuarios y conexiones conservan sus propios botones.

Antes de guardar se comprueban los campos de todas las pantallas pendientes.
Si alguno falla, se muestra su pantalla y se conservan los demás cambios. Si una
petición falla después de guardar otros apartados, no se reinicia Arby y se
mantiene lo restante para reintentar; el guardado de varios apartados no es una
transacción única. Si falla únicamente el reinicio, los cambios ya guardados se
pueden aplicar con el mismo botón. Pruebas del flujo del navegador:
`node portal/tests/global_save.test.cjs`.

### Listas de conexión

**Conexión** presenta Wi-Fi y Bluetooth como listas de ajustes: los equipos
conectados y guardados aparecen primero. Toca una red para abrir su ventana de
conexión. Solo se pide contraseña para una red protegida nueva; las guardadas
reutilizan sus credenciales. El diálogo borra la contraseña al cerrarse.

Bluetooth distingue **Mis dispositivos** y **Otros dispositivos**. Toca la fila
para conectar o desconectar; las direcciones y la ayuda quedan en desplegables.
Entrar en la pantalla consulta el estado sin iniciar una búsqueda prolongada;
**Buscar** inicia el escaneo. Los datos de interfaces e IP están en **Detalles de
conexión**. Los errores siguen visibles en el estado correspondiente.

Pruebas del flujo de selección y conexión: `node portal/tests/connections.test.cjs`.

### Eliminar perfiles de evento

Selecciona un perfil en **Contexto y frases → Perfiles de evento** y pulsa
**Eliminar evento**. El portal pide confirmación y elimina su contexto y frases.
Si está activo, guarda los otros cambios pendientes, vuelve a la base compartida,
elimina el perfil y solicita un solo reinicio. Los perfiles inactivos se eliminan
sin reiniciar. Se puede dejar la lista vacía; el perfil inicial no reaparece al
recargar. La base compartida y los demás eventos se conservan.

## Visitas y horarios de eventos

En **Visitas**, el filtro **Evento** permite consultar y descargar las conversaciones
de cada perfil. Cada visita conserva el identificador y el nombre del evento cargado
por Arby al comenzar; editar o eliminar el perfil no cambia el historial. Las visitas
anteriores a esta versión aparecen como **Sin evento asignado**. El CSV incluye el
evento y respeta los filtros de evento y fechas. El conteo sigue midiendo conversaciones,
no personas únicas, y se registra en modo evento con entrada de voz activa.

En **Contexto y frases → Perfiles de evento → Programar por fecha**, selecciona
únicamente la fecha y hora de inicio, en hora de Bogotá. Se guarda una copia del
perfil: editarlo después no modifica esa programación. Al iniciar, el portal
publica esa copia, activa modo evento y solicita reiniciar Arby. No hay fecha de
fin ni restauración automática, tampoco para programaciones de versiones anteriores.

El evento sigue activo hasta pulsar **Cerrar evento**, cambiar de perfil o activar
otro inicio programado. **Cerrar evento** vuelve a la base compartida y modo oficina;
**Cancelar inicio** anula una programación que todavía no ha empezado.

El portal revisa los inicios cada cinco segundos, sin necesitar un navegador abierto.
Deben estar encendidos el equipo y `arby-portal`, y funcionar el helper para reiniciar
Arby. En el PC se puede preparar la programación; sin helper el reinicio queda en
error y se reintenta automáticamente. Un cambio puede interrumpir una conversación.
No se permiten dos inicios a la misma hora. Si el portal estuvo apagado y pasaron
varios inicios, se aplica solo el más reciente. Los cambios manuales se conservan
hasta el siguiente inicio programado. Cancela la programación antes de eliminar
su perfil. Los datos se guardan en `event_schedules`.
