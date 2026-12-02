# Zero Espacio Pilates · MVP P3

Demostración académica del curso 2026/2027. La aplicación gestiona la agenda, las reservas y las incidencias docentes con datos ficticios. El trabajo diario del centro continúa en TIMP.

## Guía de puesta en marcha para el profesor

### 1. Abre la carpeta del proyecto

Necesitas Python 3.12 o posterior. Descomprime el ZIP de entrega y abre una terminal en la carpeta que contiene `manage.py` y `requirements.txt`. Si trabajas con Git, clona la rama `p3-mvp` y entra en el repositorio.

```sh
git clone --branch p3-mvp --single-branch https://github.com/danielsosadom/espacio_zero.git
cd espacio_zero
```

### 2. Crea la base de prueba y arranca Zero

**Windows con PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py cargar_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Si en Windows tu instalación de Python usa el comando `py`, crea el entorno con `py -m venv .venv` y sigue desde el segundo comando.

**macOS o Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py cargar_demo
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

Si el ZIP incluye la carpeta `wheels`, añade `--no-index --find-links wheels` al comando de instalación para ejecutarlo sin conexión.

Cuando la terminal muestre `Starting development server`, déjala abierta y entra desde el navegador. Pulsa **Ctrl+C** en la terminal para detener el servidor. [Abrir el acceso local de Zero](http://127.0.0.1:8000/acceso/)

### 3. Entra con un usuario de prueba

Todas las cuentas de la **demo local** usan la contraseña **`pilates`**, en minúsculas. Empieza con `admin` para revisar la gestión y usa `docente1` para ver el perfil de un instructor de Pilates.

| Usuario | Rol | Recorrido |
| --- | --- | --- |
| `admin` | Administración | Agenda, cambios en lote, cierre, incidencias y registros |
| `direccion` | Dirección | Políticas de recuperación y aprobaciones |
| `docente1` a `docente4` | Docencia | Agenda, asistencia y registro de ausencias propias |
| `cliente1` a `cliente24` | Cliente | Sus reservas, recuperaciones y avisos |

Para probar tres perfiles a la vez, abre el acceso local en tres pestañas e inicia sesión con `admin`, `docente1` y `cliente1`, una cuenta por pestaña. También puedes abrir una pestaña de acceso con **Otra sesión**.

### Si ya tenías una copia de la demo

Ejecuta `manage.py migrate` con el Python del entorno virtual para actualizar la base. Si tus cuentas todavía usan la contraseña inicial de la versión anterior, ejecuta `manage.py cargar_demo --actualizar-claves` con ese mismo intérprete para pasar a `pilates` conservando la agenda, las reservas y los créditos.

`cargar_demo --reset` borra los cambios de la demo y vuelve a crear los ejemplos. Los créditos históricos conservan su fecha al actualizar la base con `migrate`.

El servidor de demo acepta direcciones de bucle local. Django guarda la agenda, reservas y créditos en `db.sqlite3`. Tras reiniciar puede ser preciso iniciar sesión otra vez. Define `DJANGO_SECRET_KEY` con una clave local propia si necesitas conservar la sesión entre reinicios.

## Recorridos de la demo

1. En **Agenda**, abre una clase y comprueba su horario, docente, nivel, capacidad y reservas.
2. En **Planificación → Sesiones**, selecciona dos clases y previsualiza el cambio de docente. Un solapamiento o una sesión modificada entre la vista previa y la confirmación rechazan el lote completo.
3. En **Mis reservas**, abre una cancelación voluntaria. El umbral es de 12 horas exactas. Usa las pruebas con reloj controlado para comprobar 11 h 59 min, 12 h exactas y 12 h 01 min.
4. En **Incidencias → Ausencias docentes**, consulta la ausencia de `docente2`. Un sustituto disponible mantiene las reservas. Si el centro cancela, se compensan las reservas activas.
5. En **Planificación → Cierre del centro**, consulta un día con sesiones pendientes y confirma el cierre. La aplicación registra la causa y compensa las reservas activas de las sesiones incluidas. Los festivos se gestionan desde su propia pantalla.
6. En **Planificación → Alertas de ocupación**, aparecen las próximas clases grupales con una sola reserva activa. Administración decide si se celebran.
7. En **Incidencias → Recuperaciones**, comprueba cliente, sesión de origen, causa, estado y vencimiento. La ficha de cliente y su portal también muestran sus créditos.

**SUPOSICIÓN PILOTO.** Los nuevos créditos vencen al cabo de un mes natural desde su concesión, con ajuste al último día cuando el mes siguiente es más corto. Dirección puede cambiar la fecha inicial y, si procede, el número de días para créditos nuevos. Una cancelación del centro devuelve el crédito que ya se estaba usando y deja constancia de la compensación.

## Estado del alcance

| Estado | Contenido |
| --- | --- |
| Implementado y verificado | Agenda persistente, edición masiva atómica, umbral de 12 h, sustitución, compensación por ausencia y cierre, registro de recuperaciones, vencimiento visible y alerta de una reserva grupal |
| Implementado para la demo | Login con roles, portal de cliente, traslado, consumo de créditos y festivos según el día habitual y la modalidad de una clase semanal |
| Prototipo | Cuotas, remesa simulada y borradores de factura sin validez fiscal |
| Futuro o excluido | Operación productiva y evaluación con el centro. Cobros reales, TIMP, correo externo, WhatsApp, SMS y datos clínicos quedan fuera de P3 |

Los avisos se guardan en la aplicación. La simulación de correo se imprime en consola. La interfaz emplea la paleta clara facilitada, tarjetas de 10 px de radio y tablas con desplazamiento dentro de su contenedor.

## Pruebas y mantenimiento

El entorno de referencia usa Python 3.12.14, Django 6.1.4, SQLite 3.53.1 y la zona `Atlantic/Canary`. Las dependencias Python están fijadas en `requirements.txt`. Bootstrap 5.3.3, Lora e Inter se sirven desde archivos locales con sus licencias en `gestion/static/gestion/vendor/`.

Con el Python del entorno virtual, ejecuta estos comandos.

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test gestion
```

`gestion/tests/test_aceptacion_p3.py` incluye los recorridos con reloj controlado y comprueba el rechazo de cierres desactualizados. Las pruebas de negocio y de interfaz reutilizan el conjunto ficticio.

En la verificación del 2 de diciembre de 2026 pasaron 90 pruebas de Django y las 12 pruebas de aceptación. Chrome completó 20 comprobaciones de vista de escritorio a 1366 px y 21 en móvil emulado a 390 px, con cero desbordamientos de página. Se verificaron la persistencia tras reiniciar y una restauración de la base de demostración.

Antes de cambiar una regla o aplicar una migración, guarda una copia de SQLite. La API `sqlite3.Connection.backup()` permite copiar la base mientras se mantiene consistente. Para ensayar una restauración, apunta `ZERO_DB_PATH` a una copia con otro nombre, arranca en otro puerto local y coteja agenda, reservas y créditos antes de volver a la base de trabajo.

El informe P3 adjunto a la entrega incluye resultados, decisiones de diseño e indicadores con periodicidad, umbral y acción correctiva.
