# Zero Espacio Pilates · Sistema de gestión (prototipo P2)

Aplicación web en Django que implementa el servicio descrito en la P2: clientes, niveles, grupos,
docentes, agenda en borrador y publicada, cambios masivos, traslados, cancelaciones (regla de 12 h),
recuperaciones, festivos, ausencias docentes, cuotas y borradores de factura.
Usa solo **datos ficticios** y no se integra con TIMP.

## Puesta en marcha

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
python manage.py migrate
python manage.py cargar_demo      # datos ficticios (usa --reset para recrearlos)
python manage.py runserver
```

Abrir http://127.0.0.1:8000 · contraseña de todos los usuarios demo: `zero2026`

| Usuario | Rol | Qué puede hacer |
|---|---|---|
| `direccion` | Dirección | Todo lo de administración, más aprobar precios y editar políticas |
| `admin` | Administración | Gestión completa: agenda, grupos, clientes, incidencias, cuotas |
| `docente1`…`docente4` | Docente | Su agenda publicada, sus alumnos, asistencia, avisar de ausencias y valorar el nivel |
| `cliente1`…`cliente24` | Cliente | Sus reservas: cancelar, cambiar de clase y usar recuperaciones; avisos |

`docente2` tiene una ausencia registrada para los próximos 3 días, así que se puede probar
el circuito de incidencia docente. `cliente22`…`cliente24` están sin valorar.

**PostgreSQL** (opcional): `pip install "psycopg[binary]"` y definir `POSTGRES_DB`, `POSTGRES_USER`,
`POSTGRES_PASSWORD`, `POSTGRES_HOST` y `POSTGRES_PORT`. Sin estas variables se usa SQLite.

## Pruebas automatizadas (T-07.1)

```bash
python manage.py test gestion
```

Son 73 pruebas y cubren:
- los límites de la regla de 12 h: 11 h 59 min, 12 h exactas, 12 h 01 min y 12 h menos 1 s;
- festivos: 1 frente a 2 clases por semana, día habitual y que no se generen derechos duplicados;
- edición masiva atómica: un conflicto deja 0 cambios, y se detectan los conflictos internos del lote, las ausencias y la concurrencia optimista;
- traslados: nivel, plazas, duplicados, solapamientos y sesiones pasadas o canceladas;
- ocupación mínima: por encima, igual y por debajo del mínimo;
- ausencias docentes con 13 h y con 3 h: sustitución, reprogramación, cancelación sin penalización y créditos;
- cuotas sin duplicados y lotes sin omisiones;
- permisos denegados por rol y por objeto, más una prueba de humo de todas las pantallas;
- la norma de interfaz (WCAG 2.1 AA y Nielsen) en todas las pantallas y perfiles.

## Identidad visual

Los estilos siguen la imagen de [zeroespaciopilates.es](https://www.zeroespaciopilates.es/):
- **Colores:** fondo arena `#f7f1e8`, marrón tierra `#2d2823`, bronce `#8d6747` y crema `#fffaf3`.
- **Tipografía:** titulares en Lora y texto en Inter, ambas de Google Fonts.
- **Formas:** botones en píldora, tarjetas redondeadas y etiquetas de sección en versalitas.

Los tonos de la web que no llegan al contraste 4.5:1 con texto pequeño se oscurecen solo cuando se usan como texto:
el bronce pasa a `#7a5838` y el gris a `#6f675e`. Todo está en `gestion/static/gestion/zero.css`.
El logotipo es un logotipo de texto. Si Zero facilita su archivo oficial, basta con sustituir el bloque `.marca` de `base.html`.

## Norma de interfaz (usuarios no especializados)

La interfaz sigue **WCAG 2.1 nivel AA** y las **10 heurísticas de usabilidad de Nielsen**.
Lo verifica `gestion/tests/test_interfaz.py`, que recorre todas las pantallas con cada perfil.

| Criterio | Cómo se cumple |
|---|---|
| Visibilidad del estado (N1) | El menú marca la sección actual (`aria-current`); migas de pan; contador de elementos seleccionados; mensajes de resultado en verde, amarillo o rojo con texto («Hecho», «Atención», «Error») |
| Lenguaje del usuario (N2) | Textos llanos («Cambiar de clase», «Sí, cancelar la clase»), glosario en *Ayuda* y sin datos técnicos en la vista del cliente |
| Control y libertad (N3) | Todos los formularios tienen «Cancelar» o «Volver» a la página de origen, sin `history.back()` |
| Consistencia (N4) | Componentes comunes: `_campo.html`, `_errores_form.html`, `_migas.html` y `zero.js` |
| Prevención de errores (N5) | Confirmación antes de toda acción destructiva o masiva (`data-confirm`); antes de cancelar, se explica si habrá recuperación; protección contra el doble envío; los botones se desactivan si no hay nada seleccionado |
| Reconocer antes que recordar (N6) | Leyenda de colores en la agenda; ayuda junto a cada campo; pasos numerados en la edición en bloque |
| Errores comprensibles (N9) | Resumen de errores arriba con enlaces a cada campo, que recibe el foco; error asociado al campo (`aria-describedby`, `aria-invalid`); páginas 403, 404 y 500 propias |
| Ayuda (N10) | Página *Ayuda* según el perfil (cliente, docente o administración), accesible también sin iniciar sesión |
| WCAG 1.3.1 / 4.1.2 | Etiqueta en todos los controles; encabezados de tabla con `scope`; un único `<h1>`; ids únicos; los botones repetidos en tablas indican a qué fila pertenecen |
| WCAG 1.4.1 / 1.4.3 | Los estados no dependen solo del color (texto, iconos y bordes discontinuos); contraste ≥ 4.5:1 (`text-bg-*`, ámbar oscuro en lugar de amarillo, gris secundario oscurecido) |
| WCAG 2.1.1 / 2.4.1 / 2.4.7 | Todo se puede usar con teclado; enlace «Saltar al contenido»; foco siempre visible; la agenda se desplaza con el teclado |
| WCAG 2.4.2 / 3.1.1 | Cada página tiene un título propio; `lang="es"` |
| WCAG 3.2.2 | Ningún formulario se envía solo al cambiar una opción |
| Móvil | Tablas desplazables; objetivos táctiles de 44 px en pantallas pequeñas; respeta «reducir movimiento» |

## Correspondencia con la P2

| Procedimiento / tarea | Implementación |
|---|---|
| T-02.1 Entidades | `gestion/models.py` (los registros clínicos quedan fuera del alcance) |
| T-02.2 Perfiles y permisos | `gestion/permisos.py` (matriz RBAC; se ve en *Administración → Matriz de permisos*) y comprobaciones por objeto en `views.py` |
| T-02.3 Datos de prueba | `python manage.py cargar_demo` (datos sintéticos) |
| T-03.1 Agenda y borradores | *Planificación → Generar borradores*; los borradores no son visibles para clientes ni docentes |
| T-03.2 Edición masiva | *Planificación → Sesiones*: filtrar (p. ej. viernes y docente), previsualizar y aplicar el lote atómico con control de versión |
| T-03.3 Traslados | «Cambiar de clase»: valida nivel, plaza y solapamiento en una transacción y conserva el historial |
| T-03.4 Ocupación mínima | *Planificación → Alertas de ocupación*: solo alerta; cancelar es decisión manual |
| T-04.1 Regla 12 h | `services.cancelar_reserva` |
| T-04.2 Festivos | *Planificación → Festivos → Aplicar* |
| T-04.3 Recuperaciones | Saldo con origen y motivo; se usa una sola vez; caducidad configurable |
| T-05.1–T-05.3 Ausencias docentes | *Incidencias → Ausencias docentes*: detección, marca URGENTE si quedan menos de 12 h, sustitución, reprogramación o cancelación por el centro y avisos |
| T-06.1–T-06.3 Cuotas | *Administración → Cuotas*: generación, pagos, fechas de cobro previstas, simulación de remesa, borradores por lote, CSV |
| Precios | Administración solicita y dirección aprueba |
| Trazabilidad | *Administración → Registro de cambios* y el historial de cada sesión |

## Decisiones pendientes con Zero (P2 §6), configurables en *Políticas*

- **Compensación cuando cancela el centro** (ausencia docente o baja ocupación): está **desactivada** por defecto
  porque no es una regla confirmada. A los clientes nunca se les penaliza, ya que la reserva queda como
  «cancelada por el centro». Mientras no se valide, administración puede conceder el crédito caso a caso
  en *Incidencias → Créditos por causa del centro*.
- **Caducidad de las recuperaciones**: vacía por defecto (sin caducidad).
- **Cancelación automática por baja ocupación**: no está implementada a propósito; el sistema solo alerta.
- **Facturación real y cobros bancarios**: fuera de alcance. Los documentos son borradores marcados como
  «sin validez fiscal» y no se envía nada al banco.
- **Mensajería**: correo de pruebas que se imprime en la consola. No hay integración con WhatsApp.
