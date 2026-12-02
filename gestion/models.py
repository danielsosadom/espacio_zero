"""
Modelo lógico (PD-02 · T-02.1).

Entidades: perfiles/roles, niveles, modalidades, docentes, clientes, grupos,
sesiones, reservas, recuperaciones, festivos, incidencias docentes,
notificaciones, cuotas, borradores de factura y registro de cambios.

Fuera del alcance inicial: registros clínicos (fisioterapia/osteopatía).
"""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


# --------------------------------------------------------------------------
# Usuarios y roles (T-02.2)
# --------------------------------------------------------------------------
class Rol(models.TextChoices):
    DIRECCION = "direccion", "Dirección"
    ADMINISTRACION = "administracion", "Administración"
    DOCENTE = "docente", "Docente"
    CLIENTE = "cliente", "Cliente"


class Perfil(models.Model):
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="perfil"
    )
    rol = models.CharField(max_length=20, choices=Rol.choices)

    class Meta:
        verbose_name_plural = "perfiles"

    def __str__(self):
        return f"{self.usuario.username} ({self.get_rol_display()})"


# --------------------------------------------------------------------------
# Configuración de políticas (reglas confirmadas y pendientes de validación)
# --------------------------------------------------------------------------
class Politica(models.Model):
    """Configuración única del vencimiento provisional de las recuperaciones."""

    HORAS_ANTELACION_CANCELACION = 12

    class InicioVigencia(models.TextChoices):
        CONCESION = "concesion", "Concesión del crédito"
        CANCELACION = "cancelacion", "Cancelación registrada"
        SESION = "sesion", "Inicio de la sesión de origen"

    inicio_vigencia_recuperacion = models.CharField(
        "inicio de vigencia",
        max_length=12, choices=InicioVigencia.choices, default=InicioVigencia.CONCESION,
        help_text="SUPOSICIÓN PILOTO: la concesión del crédito es el punto de partida provisional.",
    )
    caducidad_recuperacion_dias = models.PositiveIntegerField(
        "duración en días (opcional)",
        null=True, blank=True,
        help_text="Si se deja vacío, se calcula un mes natural desde el inicio de vigencia.",
    )
    validada_por = models.CharField(max_length=120, blank=True)
    validada_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "política"
        verbose_name_plural = "políticas"

    def __str__(self):
        return "Políticas del centro"

    @classmethod
    def actual(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


# --------------------------------------------------------------------------
# Catálogos
# --------------------------------------------------------------------------
class Nivel(models.Model):
    nombre = models.CharField(max_length=50, unique=True)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["orden"]
        verbose_name_plural = "niveles"

    def __str__(self):
        return self.nombre


class Modalidad(models.Model):
    class Tipo(models.TextChoices):
        PRIVADA = "privada", "Privada"
        SEMIPRIVADA = "semiprivada", "Semiprivada"
        GRUPAL = "grupal", "Grupal"

    nombre = models.CharField(max_length=80, unique=True)
    tipo = models.CharField(max_length=15, choices=Tipo.choices)
    clases_semanales = models.PositiveSmallIntegerField(default=1)
    precio_mensual = models.DecimalField(max_digits=8, decimal_places=2)
    capacidad_por_defecto = models.PositiveSmallIntegerField(default=8)

    class Meta:
        ordering = ["tipo", "clases_semanales"]
        verbose_name_plural = "modalidades"

    def __str__(self):
        return self.nombre


class SolicitudCambioPrecio(models.Model):
    """Los cambios de precio requieren el visto bueno de dirección (T-06.1)."""

    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        APROBADA = "aprobada", "Aprobada"
        RECHAZADA = "rechazada", "Rechazada"

    modalidad = models.ForeignKey(Modalidad, on_delete=models.CASCADE)
    precio_anterior = models.DecimalField(max_digits=8, decimal_places=2)
    precio_nuevo = models.DecimalField(max_digits=8, decimal_places=2)
    solicitada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    solicitada_en = models.DateTimeField(auto_now_add=True)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    resuelta_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    resuelta_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-solicitada_en"]


# --------------------------------------------------------------------------
# Personas
# --------------------------------------------------------------------------
class Docente(models.Model):
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="docente",
    )
    nombre = models.CharField(max_length=120)
    email = models.EmailField(blank=True)
    es_fisioterapeuta = models.BooleanField(default=False)
    es_osteopata = models.BooleanField(default=False)
    niveles = models.ManyToManyField(
        Nivel, blank=True, help_text="Niveles que puede impartir (para sustituciones)."
    )
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Cliente(models.Model):
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="cliente",
    )
    nombre = models.CharField(max_length=80)
    apellidos = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    telefono = models.CharField(max_length=20, blank=True)
    modalidad = models.ForeignKey(Modalidad, null=True, blank=True, on_delete=models.PROTECT)
    # Para entrar en grupo se requiere valoración de nivel (regla confirmada).
    nivel = models.ForeignKey(Nivel, null=True, blank=True, on_delete=models.PROTECT)
    fecha_valoracion = models.DateField(null=True, blank=True)
    valorado_por = models.ForeignKey(
        Docente, null=True, blank=True, on_delete=models.SET_NULL, related_name="valoraciones"
    )
    activo = models.BooleanField(default=True)
    alta = models.DateField(default=timezone.localdate)

    class Meta:
        ordering = ["apellidos", "nombre"]

    def __str__(self):
        return f"{self.nombre} {self.apellidos}".strip()

    @property
    def valorado(self):
        return self.nivel_id is not None and self.fecha_valoracion is not None


# --------------------------------------------------------------------------
# Agenda
# --------------------------------------------------------------------------
class DiaSemana(models.IntegerChoices):
    LUNES = 0, "Lunes"
    MARTES = 1, "Martes"
    MIERCOLES = 2, "Miércoles"
    JUEVES = 3, "Jueves"
    VIERNES = 4, "Viernes"
    SABADO = 5, "Sábado"


class Grupo(models.Model):
    """Clase recurrente semanal: conjunto de clientes del mismo nivel."""

    nombre = models.CharField(max_length=80)
    nivel = models.ForeignKey(Nivel, on_delete=models.PROTECT)
    modalidad_tipo = models.CharField(
        max_length=15, choices=Modalidad.Tipo.choices, default=Modalidad.Tipo.GRUPAL
    )
    docente = models.ForeignKey(Docente, on_delete=models.PROTECT, related_name="grupos")
    dia_semana = models.IntegerField(choices=DiaSemana.choices)
    hora_inicio = models.TimeField()
    duracion_min = models.PositiveSmallIntegerField(default=55)
    capacidad = models.PositiveSmallIntegerField(default=8)
    ocupacion_minima = models.PositiveSmallIntegerField(
        default=2, help_text="Referencia del grupo. En P3 se alerta cuando una clase grupal tiene una única reserva activa."
    )
    miembros = models.ManyToManyField(Cliente, blank=True, related_name="grupos")
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["dia_semana", "hora_inicio"]

    def __str__(self):
        return f"{self.nombre} · {self.get_dia_semana_display()} {self.hora_inicio:%H:%M}"

    def clean(self):
        if self.ocupacion_minima > self.capacidad:
            raise ValidationError("La ocupación mínima no puede superar la capacidad.")


class Sesion(models.Model):
    """Clase en una fecha/hora concreta."""

    class Estado(models.TextChoices):
        BORRADOR = "borrador", "Borrador"
        PUBLICADA = "publicada", "Publicada"
        CANCELADA = "cancelada", "Cancelada"

    class MotivoCancelacion(models.TextChoices):
        NINGUNO = "", "—"
        FESTIVO = "festivo", "Festivo"
        AUSENCIA_DOCENTE = "ausencia_docente", "Ausencia docente (causa del centro)"
        BAJA_OCUPACION = "baja_ocupacion", "Baja ocupación"
        CIERRE_CENTRO = "cierre_centro", "Cierre del centro"
        OTRO = "otro", "Otro"

    grupo = models.ForeignKey(Grupo, null=True, blank=True, on_delete=models.SET_NULL, related_name="sesiones")
    nivel = models.ForeignKey(Nivel, on_delete=models.PROTECT)
    docente = models.ForeignKey(Docente, on_delete=models.PROTECT, related_name="sesiones")
    inicio = models.DateTimeField()
    fin = models.DateTimeField()
    capacidad = models.PositiveSmallIntegerField(default=8)
    ocupacion_minima = models.PositiveSmallIntegerField(default=2)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.BORRADOR)
    motivo_cancelacion = models.CharField(
        max_length=20, choices=MotivoCancelacion.choices, blank=True, default=""
    )
    # Control optimista de concurrencia: "no sobrescribir cambios ajenos" (T-03.2)
    version = models.PositiveIntegerField(default=1)
    actualizada_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["inicio"]
        verbose_name_plural = "sesiones"
        constraints = [
            models.CheckConstraint(condition=Q(fin__gt=models.F("inicio")), name="sesion_fin_posterior"),
        ]

    def __str__(self):
        local = timezone.localtime(self.inicio)
        nombre = self.grupo.nombre if self.grupo else "Sesión"
        return f"{nombre} · {local:%d/%m/%Y %H:%M}"

    @property
    def reservas_activas(self):
        return self.reservas.filter(estado__in=Reserva.ESTADOS_ACTIVOS)

    @property
    def ocupacion(self):
        if hasattr(self, "ocupadas"):
            return self.ocupadas
        return self.reservas_activas.count()

    @property
    def alerta_una_reserva(self):
        return (
            self.estado != self.Estado.CANCELADA
            and self.inicio >= timezone.now()
            and self.grupo_id is not None
            and self.grupo.modalidad_tipo == Modalidad.Tipo.GRUPAL
            and self.ocupacion == 1
        )

    @property
    def plazas_libres(self):
        return max(self.capacidad - self.ocupacion, 0)


class Reserva(models.Model):
    class Estado(models.TextChoices):
        CONFIRMADA = "confirmada", "Confirmada"
        CANCELADA = "cancelada", "Cancelada por el cliente"
        CANCELADA_CENTRO = "cancelada_centro", "Cancelada por el centro"
        ASISTIDA = "asistida", "Asistió"
        NO_ASISTIDA = "no_asistida", "No asistió"
        TRASLADADA = "trasladada", "Trasladada"

    class Origen(models.TextChoices):
        HABITUAL = "habitual", "Habitual"
        TRASLADO = "traslado", "Traslado"
        RECUPERACION = "recuperacion", "Recuperación"
        PUNTUAL = "puntual", "Puntual"

    ESTADOS_ACTIVOS = [Estado.CONFIRMADA, Estado.ASISTIDA, Estado.NO_ASISTIDA]

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name="reservas")
    sesion = models.ForeignKey(Sesion, on_delete=models.PROTECT, related_name="reservas")
    estado = models.CharField(max_length=20, choices=Estado.choices, default=Estado.CONFIRMADA)
    origen = models.CharField(max_length=15, choices=Origen.choices, default=Origen.HABITUAL)
    reserva_anterior = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        help_text="Historial: reserva de la que procede un traslado.",
    )
    creada_en = models.DateTimeField(auto_now_add=True)
    cancelada_en = models.DateTimeField(null=True, blank=True)
    antelacion_cancelacion_min = models.IntegerField(null=True, blank=True)
    recuperacion_cancelacion = models.ForeignKey(
        "Recuperacion", null=True, blank=True, editable=False, on_delete=models.SET_NULL,
        related_name="cancelaciones_compensadas",
    )

    class Meta:
        ordering = ["sesion__inicio"]
        constraints = [
            # Un cliente no puede tener dos reservas activas en la misma sesión.
            models.UniqueConstraint(
                fields=["cliente", "sesion"],
                condition=Q(estado__in=["confirmada", "asistida", "no_asistida"]),
                name="reserva_activa_unica",
            ),
        ]

    def __str__(self):
        return f"{self.cliente} → {self.sesion}"


class Recuperacion(models.Model):
    """Derecho a recuperar una sesión. Conserva siempre su motivo y origen."""

    class Motivo(models.TextChoices):
        CANCELACION_CLIENTE = "cancelacion_cliente", "Cancelación con antelación suficiente"
        FESTIVO = "festivo", "Festivo en día habitual (1 clase/semana)"
        CAUSA_CENTRO = "causa_centro", "Clase cancelada por el centro"

    class Estado(models.TextChoices):
        DISPONIBLE = "disponible", "Disponible"
        USADA = "usada", "Usada"
        CADUCADA = "caducada", "Caducada"
        ANULADA = "anulada", "Anulada"

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name="recuperaciones")
    sesion_origen = models.ForeignKey(Sesion, on_delete=models.PROTECT, related_name="recuperaciones_generadas")
    motivo = models.CharField(max_length=25, choices=Motivo.choices)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.DISPONIBLE)
    generada_en = models.DateTimeField(auto_now_add=True)
    caduca_en = models.DateTimeField(null=True, blank=True)
    reserva_destino = models.OneToOneField(
        Reserva, null=True, blank=True, on_delete=models.SET_NULL, related_name="recuperacion_usada"
    )
    usada_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-generada_en"]
        verbose_name_plural = "recuperaciones"
        constraints = [
            # Impide doble generación de derechos para la misma sesión de origen.
            models.UniqueConstraint(fields=["cliente", "sesion_origen"], name="recuperacion_unica_por_origen"),
        ]

    def __str__(self):
        return f"{self.cliente} · {self.get_motivo_display()} · {self.get_estado_display()}"

    @property
    def estado_efectivo(self):
        if self.estado == self.Estado.DISPONIBLE and self.caduca_en is not None and self.caduca_en <= timezone.now():
            return self.Estado.CADUCADA
        return self.estado

    def get_estado_efectivo_display(self):
        return self.Estado(self.estado_efectivo).label

    @property
    def vigente(self):
        return self.estado_efectivo == self.Estado.DISPONIBLE


class Festivo(models.Model):
    fecha = models.DateField(unique=True)
    descripcion = models.CharField(max_length=120)
    aplicado = models.BooleanField(default=False)

    class Meta:
        ordering = ["fecha"]

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y} · {self.descripcion}"


# --------------------------------------------------------------------------
# Incidencias docentes (PD-05)
# --------------------------------------------------------------------------
class IncidenciaDocente(models.Model):
    class Estado(models.TextChoices):
        ABIERTA = "abierta", "Abierta"
        RESUELTA = "resuelta", "Resuelta"

    docente = models.ForeignKey(Docente, on_delete=models.PROTECT, related_name="incidencias")
    inicio = models.DateTimeField()
    fin = models.DateTimeField()
    # Solo motivo operativo mínimo: no registrar diagnósticos ni datos médicos.
    motivo_operativo = models.CharField(
        max_length=80, help_text="Motivo operativo mínimo (p. ej. «indisposición», «asunto personal»). "
        "No introducir diagnósticos ni datos de salud."
    )
    registrada_en = models.DateTimeField(default=timezone.now)
    registrada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.ABIERTA)

    class Meta:
        ordering = ["-registrada_en"]
        verbose_name = "incidencia docente"
        verbose_name_plural = "incidencias docentes"

    def __str__(self):
        return f"Ausencia de {self.docente} ({timezone.localtime(self.inicio):%d/%m %H:%M})"

    def clean(self):
        if self.inicio and self.fin and self.fin <= self.inicio:
            raise ValidationError("El fin de la ausencia debe ser posterior al inicio.")


class SesionAfectada(models.Model):
    class Resolucion(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        SUSTITUCION = "sustitucion", "Sustitución"
        REPROGRAMACION = "reprogramacion", "Reprogramación"
        CANCELACION = "cancelacion", "Cancelación por el centro"

    incidencia = models.ForeignKey(IncidenciaDocente, on_delete=models.CASCADE, related_name="afectadas")
    sesion = models.ForeignKey(Sesion, on_delete=models.PROTECT, related_name="afectaciones")
    antelacion_min = models.IntegerField(help_text="Minutos entre el aviso y el inicio de la sesión.")
    resolucion = models.CharField(max_length=15, choices=Resolucion.choices, default=Resolucion.PENDIENTE)
    sustituto = models.ForeignKey(Docente, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    inicio_original = models.DateTimeField()
    nuevo_inicio = models.DateTimeField(null=True, blank=True)
    aprobada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    aprobada_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["sesion__inicio"]
        constraints = [
            models.UniqueConstraint(fields=["incidencia", "sesion"], name="afectada_unica"),
        ]

    @property
    def urgente(self):
        return self.antelacion_min < Politica.HORAS_ANTELACION_CANCELACION * 60

    @property
    def antelacion_texto(self):
        h, m = divmod(max(self.antelacion_min, 0), 60)
        return f"{h} h {m:02d} min"


# --------------------------------------------------------------------------
# Comunicación y trazabilidad
# --------------------------------------------------------------------------
class Notificacion(models.Model):
    cliente = models.ForeignKey(Cliente, null=True, blank=True, on_delete=models.CASCADE, related_name="notificaciones")
    docente = models.ForeignKey(Docente, null=True, blank=True, on_delete=models.CASCADE, related_name="notificaciones")
    asunto = models.CharField(max_length=200)
    cuerpo = models.TextField()
    creada_en = models.DateTimeField(auto_now_add=True)
    enviada = models.BooleanField(default=False)
    leida = models.BooleanField(default=False)

    class Meta:
        ordering = ["-creada_en"]
        verbose_name = "notificación"
        verbose_name_plural = "notificaciones"


class RegistroCambio(models.Model):
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    fecha = models.DateTimeField(auto_now_add=True)
    accion = models.CharField(max_length=60)
    objeto = models.CharField(max_length=60)
    objeto_id = models.CharField(max_length=40, blank=True)
    detalle = models.TextField(blank=True)

    class Meta:
        ordering = ["-fecha"]
        verbose_name = "registro de cambio"
        verbose_name_plural = "registro de cambios"

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y %H:%M} · {self.accion} · {self.objeto} {self.objeto_id}"


# --------------------------------------------------------------------------
# Gestión administrativa (PD-06)
# --------------------------------------------------------------------------
class Cuota(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        PAGADA = "pagada", "Pagada"

    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="cuotas")
    modalidad = models.ForeignKey(Modalidad, on_delete=models.PROTECT)
    periodo = models.DateField(help_text="Primer día del mes al que corresponde.")
    importe = models.DecimalField(max_digits=8, decimal_places=2)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    fecha_cobro_prevista = models.DateField(null=True, blank=True)
    pagada_en = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-periodo", "cliente__apellidos"]
        constraints = [
            models.UniqueConstraint(fields=["cliente", "periodo"], name="cuota_unica_cliente_periodo"),
            models.CheckConstraint(condition=Q(importe__gte=0), name="cuota_importe_no_negativo"),
        ]

    def __str__(self):
        return f"{self.cliente} · {self.periodo:%m/%Y} · {self.importe} €"


class LoteFacturacion(models.Model):
    periodo = models.DateField()
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    creado_en = models.DateTimeField(auto_now_add=True)
    num_borradores = models.PositiveIntegerField(default=0)
    total = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    class Meta:
        ordering = ["-creado_en"]
        verbose_name = "lote de facturación"
        verbose_name_plural = "lotes de facturación"


class FacturaBorrador(models.Model):
    """Documento preliminar SIN validez fiscal (T-06.2)."""

    cuota = models.OneToOneField(Cuota, on_delete=models.PROTECT, related_name="borrador")
    lote = models.ForeignKey(LoteFacturacion, on_delete=models.CASCADE, related_name="borradores")
    referencia = models.CharField(max_length=30, unique=True)
    concepto = models.CharField(max_length=200)
    importe = models.DecimalField(max_digits=8, decimal_places=2)
    generada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["referencia"]
        verbose_name = "factura borrador"
        verbose_name_plural = "facturas borrador"

    def __str__(self):
        return self.referencia
