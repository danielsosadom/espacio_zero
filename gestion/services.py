"""
Reglas de negocio del servicio (PD-03, PD-04, PD-05, PD-06).

Toda operación que modifica varias filas se ejecuta dentro de una transacción
atómica: si falla una validación, no queda ningún cambio parcial.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone

from .models import (
    Cliente,
    Cuota,
    Docente,
    FacturaBorrador,
    Festivo,
    Grupo,
    IncidenciaDocente,
    LoteFacturacion,
    Modalidad,
    Notificacion,
    Politica,
    RegistroCambio,
    Recuperacion,
    Reserva,
    Sesion,
    SesionAfectada,
    SolicitudCambioPrecio,
)


class ReglaNegocioError(Exception):
    """Operación rechazada por una regla del centro. El mensaje se muestra al usuario."""


# ==========================================================================
# Utilidades
# ==========================================================================
def ahora():
    return timezone.now()


def local_aware(d: date, t: time) -> datetime:
    return timezone.make_aware(datetime.combine(d, t))


def rango_dia(d: date):
    inicio = local_aware(d, time.min)
    return inicio, inicio + timedelta(days=1)


def registrar(usuario, accion, obj, detalle=""):
    RegistroCambio.objects.create(
        usuario=usuario if (usuario and usuario.is_authenticated) else None,
        accion=accion,
        objeto=obj.__class__.__name__ if obj is not None else "",
        objeto_id=str(getattr(obj, "pk", "") or ""),
        detalle=detalle,
    )


def notificar(asunto, cuerpo, cliente=None, docente=None):
    """Registra el aviso y lo envía por correo de pruebas si hay dirección."""
    n = Notificacion.objects.create(cliente=cliente, docente=docente, asunto=asunto, cuerpo=cuerpo)
    destinatario = (cliente.email if cliente else "") or (docente.email if docente else "")
    if destinatario:
        try:
            send_mail(asunto, cuerpo, None, [destinatario], fail_silently=False)
            n.enviada = True
            n.save(update_fields=["enviada"])
        except Exception:  # el aviso queda registrado aunque falle el envío
            pass
    return n


def fmt(dt):
    return timezone.localtime(dt).strftime("%d/%m/%Y %H:%M")


# ==========================================================================
# PD-03 · Agenda, borradores y edición masiva
# ==========================================================================
def asignar_a_grupo(cliente: Cliente, grupo: Grupo, usuario=None):
    """Regla confirmada: para entrar en grupo se requiere valoración de nivel."""
    if not cliente.valorado:
        raise ReglaNegocioError(f"{cliente} no tiene valoración de nivel: no puede entrar en un grupo.")
    if cliente.nivel_id != grupo.nivel_id:
        raise ReglaNegocioError(
            f"El nivel de {cliente} ({cliente.nivel}) no coincide con el del grupo ({grupo.nivel})."
        )
    if grupo.miembros.filter(pk=cliente.pk).exists():
        raise ReglaNegocioError(f"{cliente} ya pertenece a {grupo.nombre}.")
    if grupo.miembros.count() >= grupo.capacidad:
        raise ReglaNegocioError(f"El grupo {grupo.nombre} está completo.")
    grupo.miembros.add(cliente)
    registrar(usuario, "Asignar a grupo", grupo, f"Cliente {cliente.pk} · {cliente}")


def conflictos_docente(docente: Docente, inicio, fin, excluir_ids=()):
    """Devuelve una lista de textos con solapamientos de agenda o ausencias registradas."""
    conflictos = []
    solapadas = (
        Sesion.objects.filter(docente=docente, inicio__lt=fin, fin__gt=inicio)
        .exclude(estado=Sesion.Estado.CANCELADA)
        .exclude(pk__in=list(excluir_ids))
    )
    for s in solapadas:
        conflictos.append(f"{docente} ya imparte «{s}».")
    ausencias = IncidenciaDocente.objects.filter(docente=docente, inicio__lt=fin, fin__gt=inicio)
    for a in ausencias:
        conflictos.append(f"{docente} tiene una ausencia registrada ({fmt(a.inicio)} – {fmt(a.fin)}).")
    return conflictos


@transaction.atomic
def generar_sesiones(grupo: Grupo, desde: date, hasta: date, usuario=None):
    """T-03.1: crea sesiones recurrentes en BORRADOR (invisibles para clientes)
    e inscribe a los miembros del grupo como reservas habituales."""
    if hasta < desde:
        raise ReglaNegocioError("La fecha final debe ser posterior a la inicial.")
    if (hasta - desde).days > 186:
        raise ReglaNegocioError("Genera como máximo seis meses de agenda de una vez.")
    if grupo.capacidad < 1:
        raise ReglaNegocioError("El grupo no tiene capacidad válida.")
    if grupo.miembros.count() > grupo.capacidad:
        raise ReglaNegocioError("El grupo tiene más miembros que plazas.")

    creadas, avisos = [], []
    d = desde + timedelta(days=(grupo.dia_semana - desde.weekday()) % 7)
    miembros = list(grupo.miembros.filter(activo=True))
    while d <= hasta:
        inicio = local_aware(d, grupo.hora_inicio)
        fin = inicio + timedelta(minutes=grupo.duracion_min)
        if Sesion.objects.filter(grupo=grupo, inicio=inicio).exists():
            avisos.append(f"{d:%d/%m}: ya existía la sesión, no se duplica.")
        else:
            conflictos = conflictos_docente(grupo.docente, inicio, fin)
            if conflictos:
                avisos.append(f"{d:%d/%m}: no creada · " + " ".join(conflictos))
            else:
                s = Sesion.objects.create(
                    grupo=grupo, nivel=grupo.nivel, docente=grupo.docente, inicio=inicio, fin=fin,
                    capacidad=grupo.capacidad, ocupacion_minima=grupo.ocupacion_minima,
                )
                Reserva.objects.bulk_create(
                    [Reserva(cliente=c, sesion=s, origen=Reserva.Origen.HABITUAL) for c in miembros]
                )
                creadas.append(s)
        d += timedelta(days=7)

    registrar(usuario, "Generar borradores", grupo,
              f"{len(creadas)} sesiones del {desde:%d/%m/%Y} al {hasta:%d/%m/%Y}")
    # Si ya había festivos aplicados en el periodo, se aplican también a las nuevas sesiones.
    for f in Festivo.objects.filter(fecha__gte=desde, fecha__lte=hasta, aplicado=True):
        aplicar_festivo(f, usuario)
    return creadas, avisos


@transaction.atomic
def publicar_sesiones(sesiones, usuario=None):
    n = 0
    for s in Sesion.objects.select_for_update().filter(
        pk__in=[x.pk for x in sesiones], estado=Sesion.Estado.BORRADOR
    ):
        s.estado = Sesion.Estado.PUBLICADA
        s.version += 1
        s.save(update_fields=["estado", "version", "actualizada_en"])
        n += 1
    registrar(usuario, "Publicar sesiones", None, f"{n} sesiones publicadas")
    return n


@dataclass
class PropuestaCambio:
    sesion: Sesion
    nuevo_inicio: datetime
    nuevo_fin: datetime
    nuevo_docente: Docente
    conflictos: list = field(default_factory=list)

    @property
    def cambia(self):
        return (
            self.nuevo_inicio != self.sesion.inicio
            or self.nuevo_fin != self.sesion.fin
            or self.nuevo_docente.pk != self.sesion.docente_id
        )


def _calcular_lote(sesiones, nuevo_docente=None, nueva_hora=None, nueva_duracion=None):
    propuestas = []
    for s in sesiones:
        ini_local = timezone.localtime(s.inicio)
        inicio = local_aware(ini_local.date(), nueva_hora) if nueva_hora else s.inicio
        dur = timedelta(minutes=nueva_duracion) if nueva_duracion else (s.fin - s.inicio)
        propuestas.append(PropuestaCambio(s, inicio, inicio + dur, nuevo_docente or s.docente))

    ids = [s.pk for s in sesiones]
    for p in propuestas:
        if p.sesion.estado == Sesion.Estado.CANCELADA:
            p.conflictos.append("La sesión está cancelada.")
            continue
        if p.nuevo_inicio <= ahora():
            p.conflictos.append("La sesión ya ha comenzado o es pasada.")
        if not p.cambia:
            continue
        # Conflictos con sesiones que no forman parte del lote
        p.conflictos += conflictos_docente(p.nuevo_docente, p.nuevo_inicio, p.nuevo_fin, excluir_ids=ids)
        # Conflictos dentro del propio lote
        for q in propuestas:
            if q is p or q.sesion.estado == Sesion.Estado.CANCELADA:
                continue
            if (q.nuevo_docente.pk == p.nuevo_docente.pk and q.nuevo_inicio < p.nuevo_fin
                    and q.nuevo_fin > p.nuevo_inicio):
                p.conflictos.append(f"Se solapa con otra sesión del lote («{q.sesion}»).")
    return propuestas


def previsualizar_cambio_masivo(sesion_ids, nuevo_docente=None, nueva_hora=None, nueva_duracion=None):
    sesiones = list(Sesion.objects.filter(pk__in=sesion_ids).select_related("docente", "grupo"))
    return _calcular_lote(sesiones, nuevo_docente, nueva_hora, nueva_duracion)


class CambioMasivoError(ReglaNegocioError):
    def __init__(self, propuestas, mensaje="El lote tiene conflictos y no se ha aplicado ningún cambio."):
        super().__init__(mensaje)
        self.propuestas = propuestas


def aplicar_cambio_masivo(sesion_ids, versiones, nuevo_docente=None, nueva_hora=None,
                          nueva_duracion=None, usuario=None):
    """T-03.2: aplica el lote como operación atómica.

    `versiones` = {sesion_id: version vista en la previsualización}. Si otra
    persona modificó alguna sesión entretanto, se rechaza el lote completo.
    """
    if not (nuevo_docente or nueva_hora or nueva_duracion):
        raise ReglaNegocioError("Indica al menos un cambio (docente, hora o duración).")
    if not sesion_ids:
        raise ReglaNegocioError("No se ha seleccionado ninguna sesión.")
    with transaction.atomic():
        sesiones = list(
            Sesion.objects.select_for_update().filter(pk__in=sesion_ids).select_related("docente", "grupo")
        )
        if len(sesiones) != len(set(sesion_ids)):
            raise ReglaNegocioError("Alguna sesión seleccionada ya no existe.")
        for s in sesiones:
            if versiones.get(s.pk) != s.version:
                raise ReglaNegocioError(
                    f"«{s}» ha sido modificada por otra persona desde la previsualización. "
                    "Vuelve a previsualizar el lote."
                )
        propuestas = _calcular_lote(sesiones, nuevo_docente, nueva_hora, nueva_duracion)
        if any(p.conflictos for p in propuestas):
            raise CambioMasivoError(propuestas)

        cambiadas = []
        for p in propuestas:
            if not p.cambia:
                continue
            s = p.sesion
            antes = f"{fmt(s.inicio)} con {s.docente}"
            cambio_docente = p.nuevo_docente.pk != s.docente_id
            cambio_hora = p.nuevo_inicio != s.inicio or p.nuevo_fin != s.fin
            s.inicio, s.fin, s.docente = p.nuevo_inicio, p.nuevo_fin, p.nuevo_docente
            s.version += 1
            s.save()
            cambiadas.append(s)
            registrar(usuario, "Edición masiva", s, f"Antes: {antes} · Después: {fmt(s.inicio)} con {s.docente}")
            if s.estado == Sesion.Estado.PUBLICADA:
                _avisar_cambio_sesion(s, cambio_docente, cambio_hora)
    return cambiadas


def _avisar_cambio_sesion(sesion, cambio_docente, cambio_hora):
    partes = []
    if cambio_docente:
        partes.append(f"la clase la impartirá {sesion.docente}")
    if cambio_hora:
        partes.append(f"el nuevo horario es {fmt(sesion.inicio)}")
    cuerpo = (f"Te informamos de un cambio en tu clase «{sesion}»: " + " y ".join(partes) +
              ". Si no puedes asistir, ponte en contacto con el centro.")
    for r in sesion.reservas.filter(estado=Reserva.Estado.CONFIRMADA).select_related("cliente"):
        notificar("Cambio en tu clase", cuerpo, cliente=r.cliente)


# --------------------------------------------------------------------------
# Visibilidad (borradores invisibles para clientes)
# --------------------------------------------------------------------------
def sesiones_visibles_para(usuario):
    from .permisos import rol_de
    from .models import Rol

    rol = rol_de(usuario)
    qs = Sesion.objects.select_related("grupo", "docente", "nivel")
    if rol in (Rol.DIRECCION, Rol.ADMINISTRACION):
        return qs
    if rol == Rol.DOCENTE:
        return qs.filter(docente__usuario=usuario).exclude(estado=Sesion.Estado.BORRADOR)
    if rol == Rol.CLIENTE:
        return qs.filter(estado__in=[Sesion.Estado.PUBLICADA, Sesion.Estado.CANCELADA])
    return qs.none()


# --------------------------------------------------------------------------
# T-03.3 · Traslado entre clases
# --------------------------------------------------------------------------
def _validar_plaza(cliente: Cliente, sesion: Sesion, momento, excluir_reserva=None):
    if sesion.estado != Sesion.Estado.PUBLICADA:
        raise ReglaNegocioError("La sesión de destino no está publicada o está cancelada.")
    if sesion.inicio <= momento:
        raise ReglaNegocioError("La sesión de destino ya ha comenzado.")
    if not cliente.valorado:
        raise ReglaNegocioError("El cliente no tiene valoración de nivel.")
    if sesion.nivel_id != cliente.nivel_id:
        raise ReglaNegocioError(
            f"Nivel incompatible: la sesión es de nivel {sesion.nivel} y el cliente es de nivel {cliente.nivel}."
        )
    activas = Reserva.objects.filter(cliente=cliente, estado__in=Reserva.ESTADOS_ACTIVOS)
    if excluir_reserva:
        activas = activas.exclude(pk=excluir_reserva.pk)
    if activas.filter(sesion=sesion).exists():
        raise ReglaNegocioError("El cliente ya tiene reserva en esa sesión.")
    if activas.filter(sesion__inicio__lt=sesion.fin, sesion__fin__gt=sesion.inicio).exists():
        raise ReglaNegocioError("El cliente ya tiene otra clase a esa hora.")
    if sesion.reservas.filter(estado__in=Reserva.ESTADOS_ACTIVOS).count() >= sesion.capacidad:
        raise ReglaNegocioError("No quedan plazas libres en la sesión de destino.")


def trasladar_reserva(reserva: Reserva, sesion_destino: Sesion, usuario=None, momento=None):
    """Regla confirmada: el cambio entre clases puede hacerse cualquier día si el nivel es compatible."""
    momento = momento or ahora()
    with transaction.atomic():
        reserva = Reserva.objects.select_for_update().select_related("sesion", "cliente").get(pk=reserva.pk)
        destino = Sesion.objects.select_for_update().get(pk=sesion_destino.pk)
        if reserva.estado != Reserva.Estado.CONFIRMADA:
            raise ReglaNegocioError("Solo se pueden trasladar reservas confirmadas.")
        if reserva.sesion.inicio <= momento:
            raise ReglaNegocioError("La clase de origen ya ha comenzado.")
        if destino.pk == reserva.sesion_id:
            raise ReglaNegocioError("La sesión de destino es la misma que la de origen.")
        _validar_plaza(reserva.cliente, destino, momento, excluir_reserva=reserva)

        reserva.estado = Reserva.Estado.TRASLADADA
        reserva.save(update_fields=["estado"])
        nueva = Reserva.objects.create(
            cliente=reserva.cliente, sesion=destino, origen=Reserva.Origen.TRASLADO, reserva_anterior=reserva
        )
        # Si la reserva procedía de una recuperación, el crédito acompaña a la nueva reserva.
        rec = Recuperacion.objects.filter(reserva_destino=reserva).first()
        if rec:
            rec.reserva_destino = nueva
            rec.save(update_fields=["reserva_destino"])
        registrar(usuario, "Traslado", nueva, f"De «{reserva.sesion}» a «{destino}»")
        return nueva


# ==========================================================================
# PD-04 · Cancelaciones y recuperaciones
# ==========================================================================
def _caducidad(momento):
    dias = Politica.actual().caducidad_recuperacion_dias
    return momento + timedelta(days=dias) if dias else None


def cancelar_reserva(reserva: Reserva, usuario=None, momento=None):
    """T-04.1 · Regla confirmada de 12 horas.

    antelación >= 12 h → genera derecho a recuperación.
    antelación  < 12 h → sin recuperación.
    Si la reserva era el uso de una recuperación: con antelación suficiente se
    devuelve el crédito; si no, el crédito se considera consumido.
    """
    momento = momento or ahora()
    politica = Politica.actual()
    with transaction.atomic():
        reserva = Reserva.objects.select_for_update().select_related("sesion", "cliente").get(pk=reserva.pk)
        if reserva.estado != Reserva.Estado.CONFIRMADA:
            raise ReglaNegocioError("La reserva no está confirmada.")
        sesion = reserva.sesion
        antelacion = sesion.inicio - momento
        if antelacion <= timedelta(0):
            raise ReglaNegocioError("La sesión ya ha comenzado: no se puede cancelar.")

        # Sesión reprogramada por el centro: la causa no es del cliente (no se penaliza).
        if sesion.afectaciones.filter(resolucion=SesionAfectada.Resolucion.REPROGRAMACION).exists():
            return _cancelar_reserva_por_centro(reserva, usuario, momento, "reprogramación por el centro"), None

        recuperable = antelacion >= timedelta(hours=politica.horas_antelacion_cancelacion)
        reserva.estado = Reserva.Estado.CANCELADA
        reserva.cancelada_en = momento
        reserva.antelacion_cancelacion_min = int(antelacion.total_seconds() // 60)
        reserva.save()

        recuperacion = None
        credito_previo = Recuperacion.objects.filter(reserva_destino=reserva).first()
        if credito_previo:
            if recuperable:
                credito_previo.estado = Recuperacion.Estado.DISPONIBLE
                credito_previo.reserva_destino = None
                credito_previo.usada_en = None
                credito_previo.save()
                recuperacion = credito_previo
        elif recuperable:
            recuperacion, _ = Recuperacion.objects.get_or_create(
                cliente=reserva.cliente, sesion_origen=sesion,
                defaults={"motivo": Recuperacion.Motivo.CANCELACION_CLIENTE, "caduca_en": _caducidad(momento)},
            )
        h, m = divmod(reserva.antelacion_cancelacion_min, 60)
        registrar(usuario, "Cancelación cliente", reserva,
                  f"Antelación {h} h {m:02d} min · {'con' if recuperable else 'sin'} derecho a recuperación")
        return reserva, recuperacion


def aplicar_festivo(festivo: Festivo, usuario=None):
    """T-04.2 · Excepción por festivos.

    Se cancelan las sesiones de ese día. Solo genera recuperación quien contrata
    UNA clase semanal y el festivo coincide con su día habitual (reserva habitual
    de su grupo). Nunca se generan derechos duplicados.
    """
    generadas = 0
    with transaction.atomic():
        ini, fin = rango_dia(festivo.fecha)
        sesiones = Sesion.objects.select_for_update().filter(inicio__gte=ini, inicio__lt=fin).exclude(
            estado=Sesion.Estado.CANCELADA
        )
        for s in sesiones:
            s.estado = Sesion.Estado.CANCELADA
            s.motivo_cancelacion = Sesion.MotivoCancelacion.FESTIVO
            s.version += 1
            s.save()
            for r in s.reservas.filter(estado=Reserva.Estado.CONFIRMADA).select_related("cliente__modalidad"):
                r.estado = Reserva.Estado.CANCELADA_CENTRO
                r.cancelada_en = ahora()
                r.save()
                # Quien usaba una recuperación en esta sesión recupera su crédito.
                previo = Recuperacion.objects.filter(reserva_destino=r).first()
                if previo:
                    previo.estado = Recuperacion.Estado.DISPONIBLE
                    previo.reserva_destino = None
                    previo.usada_en = None
                    previo.save()
                    continue
                c = r.cliente
                una_semanal = c.modalidad is not None and c.modalidad.clases_semanales == 1
                dia_habitual = (
                    r.origen == Reserva.Origen.HABITUAL and s.grupo is not None
                    and s.grupo.dia_semana == festivo.fecha.weekday()
                    and s.grupo.miembros.filter(pk=c.pk).exists()
                )
                if una_semanal and dia_habitual:
                    _, creada = Recuperacion.objects.get_or_create(
                        cliente=c, sesion_origen=s,
                        defaults={"motivo": Recuperacion.Motivo.FESTIVO, "caduca_en": _caducidad(ahora())},
                    )
                    generadas += creada
                    cuerpo = (f"El {festivo.fecha:%d/%m/%Y} es festivo ({festivo.descripcion}). "
                              "Como contratas una clase semanal y coincide con tu día habitual, "
                              "tienes una recuperación disponible.")
                else:
                    cuerpo = (f"El {festivo.fecha:%d/%m/%Y} es festivo ({festivo.descripcion}) y "
                              f"la clase «{s}» no se celebra.")
                notificar("Clase no celebrada por festivo", cuerpo, cliente=c)
        festivo.aplicado = True
        festivo.save(update_fields=["aplicado"])
        registrar(usuario, "Aplicar festivo", festivo, f"{len(sesiones)} sesiones canceladas · {generadas} recuperaciones")
    return len(sesiones), generadas


def usar_recuperacion(recuperacion: Recuperacion, sesion_destino: Sesion, usuario=None, momento=None):
    """T-04.3 · Consume un crédito una sola vez y conserva su origen."""
    momento = momento or ahora()
    # La caducidad se registra fuera de la transacción de reserva para que el error no la revierta.
    caducadas = Recuperacion.objects.filter(
        pk=recuperacion.pk, estado=Recuperacion.Estado.DISPONIBLE, caduca_en__lte=momento
    ).update(estado=Recuperacion.Estado.CADUCADA)
    if caducadas:
        raise ReglaNegocioError("La recuperación ha caducado.")
    with transaction.atomic():
        rec = Recuperacion.objects.select_for_update().select_related("cliente").get(pk=recuperacion.pk)
        destino = Sesion.objects.select_for_update().get(pk=sesion_destino.pk)
        if rec.estado != Recuperacion.Estado.DISPONIBLE:
            raise ReglaNegocioError("Esta recuperación ya se ha utilizado, ha caducado o no está disponible.")
        _validar_plaza(rec.cliente, destino, momento)
        reserva = Reserva.objects.create(cliente=rec.cliente, sesion=destino, origen=Reserva.Origen.RECUPERACION)
        rec.estado = Recuperacion.Estado.USADA
        rec.reserva_destino = reserva
        rec.usada_en = momento
        rec.save()
        registrar(usuario, "Usar recuperación", rec, f"Origen «{rec.sesion_origen}» → destino «{destino}»")
        return reserva


def sesiones_compatibles(cliente: Cliente, momento=None, excluir_sesion=None):
    """Sesiones publicadas y futuras del nivel del cliente con plaza libre."""
    momento = momento or ahora()
    if not cliente.valorado:
        return Sesion.objects.none()
    qs = (
        Sesion.objects.filter(estado=Sesion.Estado.PUBLICADA, nivel=cliente.nivel, inicio__gt=momento)
        .annotate(ocupadas=Count("reservas", filter=Q(reservas__estado__in=Reserva.ESTADOS_ACTIVOS)))
        .exclude(reservas__cliente=cliente, reservas__estado__in=Reserva.ESTADOS_ACTIVOS)
        .select_related("grupo", "docente")
    )
    if excluir_sesion:
        qs = qs.exclude(pk=excluir_sesion.pk)
    resultado = []
    for s in qs:
        s.libres = s.capacidad - s.ocupadas
        if s.libres > 0:
            resultado.append(s)
    return resultado


# --------------------------------------------------------------------------
# T-03.4 · Ocupación mínima (solo alerta; la cancelación no se presume autorizada)
# --------------------------------------------------------------------------
def sesiones_baja_ocupacion(desde=None, hasta=None):
    desde = desde or ahora()
    hasta = hasta or desde + timedelta(days=14)
    qs = (
        Sesion.objects.filter(inicio__gte=desde, inicio__lt=hasta)
        .exclude(estado=Sesion.Estado.CANCELADA)
        .annotate(ocupadas=Count("reservas", filter=Q(reservas__estado__in=Reserva.ESTADOS_ACTIVOS)))
        .select_related("grupo", "docente")
    )
    return [s for s in qs if s.ocupadas < s.ocupacion_minima]


# ==========================================================================
# Cancelación por causa del centro (común a ausencias docentes y baja ocupación)
# ==========================================================================
def _cancelar_reserva_por_centro(reserva, usuario, momento, causa):
    reserva.estado = Reserva.Estado.CANCELADA_CENTRO
    reserva.cancelada_en = momento
    reserva.antelacion_cancelacion_min = int((reserva.sesion.inicio - momento).total_seconds() // 60)
    reserva.save()
    previo = Recuperacion.objects.filter(reserva_destino=reserva).first()
    if previo:  # devolver el crédito que el cliente estaba usando
        previo.estado = Recuperacion.Estado.DISPONIBLE
        previo.reserva_destino = None
        previo.usada_en = None
        previo.save()
    elif Politica.actual().compensar_cancelacion_centro:
        Recuperacion.objects.get_or_create(
            cliente=reserva.cliente, sesion_origen=reserva.sesion,
            defaults={"motivo": Recuperacion.Motivo.CAUSA_CENTRO, "caduca_en": _caducidad(momento)},
        )
    registrar(usuario, "Cancelación por el centro", reserva, f"Causa: {causa} (sin penalización al cliente)")
    return reserva


def cancelar_sesion_por_centro(sesion: Sesion, motivo, usuario=None, momento=None):
    """El centro no celebra la clase. Nunca se aplica la penalización de <12 h al cliente."""
    momento = momento or ahora()
    with transaction.atomic():
        sesion = Sesion.objects.select_for_update().get(pk=sesion.pk)
        if sesion.estado == Sesion.Estado.CANCELADA:
            raise ReglaNegocioError("La sesión ya estaba cancelada.")
        sesion.estado = Sesion.Estado.CANCELADA
        sesion.motivo_cancelacion = motivo
        sesion.version += 1
        sesion.save()
        afectados = []
        for r in sesion.reservas.filter(estado=Reserva.Estado.CONFIRMADA).select_related("cliente"):
            _cancelar_reserva_por_centro(r, usuario, momento, sesion.get_motivo_cancelacion_display())
            afectados.append(r.cliente)
        compensa = Politica.actual().compensar_cancelacion_centro
        for c in afectados:
            cuerpo = (f"Lamentamos informarte de que la clase «{sesion}» no podrá celebrarse "
                      f"({sesion.get_motivo_cancelacion_display().lower()}). ")
            cuerpo += ("Se te ha asignado una recuperación." if compensa else
                       "No se te aplicará ninguna penalización; el centro se pondrá en contacto contigo "
                       "para ofrecerte una alternativa.")
            notificar("Clase cancelada por el centro", cuerpo, cliente=c)
        registrar(usuario, "Cancelar sesión (centro)", sesion,
                  f"Motivo: {sesion.get_motivo_cancelacion_display()} · {len(afectados)} clientes avisados")
        return afectados


def conceder_credito_centro(reserva: Reserva, usuario=None):
    """Concesión manual de crédito cuando la política automática no está activada."""
    if reserva.estado != Reserva.Estado.CANCELADA_CENTRO:
        raise ReglaNegocioError("Solo se concede crédito a reservas canceladas por el centro.")
    try:
        with transaction.atomic():
            rec = Recuperacion.objects.create(
                cliente=reserva.cliente, sesion_origen=reserva.sesion,
                motivo=Recuperacion.Motivo.CAUSA_CENTRO, caduca_en=_caducidad(ahora()),
            )
    except IntegrityError:
        raise ReglaNegocioError("Ese cliente ya tiene un crédito por esta sesión.")
    registrar(usuario, "Conceder crédito (centro)", rec, f"Reserva {reserva.pk}")
    notificar("Recuperación disponible",
              f"Se te ha concedido una recuperación por la clase «{reserva.sesion}».", cliente=reserva.cliente)
    return rec


def reservas_pendientes_de_credito():
    """Reservas canceladas por el centro (no festivos) que aún no tienen crédito asociado."""
    from django.db.models import Exists, OuterRef

    tiene_credito = Recuperacion.objects.filter(cliente=OuterRef("cliente"), sesion_origen=OuterRef("sesion"))
    return (
        Reserva.objects.filter(estado=Reserva.Estado.CANCELADA_CENTRO)
        .exclude(sesion__motivo_cancelacion=Sesion.MotivoCancelacion.FESTIVO)
        .exclude(Exists(tiene_credito))
        .select_related("cliente", "sesion")
    )


# ==========================================================================
# PD-05 · Ausencias docentes
# ==========================================================================
def registrar_incidencia(docente: Docente, inicio, fin, motivo_operativo, usuario=None, momento=None):
    """T-05.1: registra la ausencia y detecta exactamente las sesiones del intervalo."""
    momento = momento or ahora()
    if fin <= inicio:
        raise ReglaNegocioError("El fin de la ausencia debe ser posterior al inicio.")
    with transaction.atomic():
        inc = IncidenciaDocente.objects.create(
            docente=docente, inicio=inicio, fin=fin, motivo_operativo=motivo_operativo.strip()[:80],
            registrada_en=momento, registrada_por=usuario if (usuario and usuario.is_authenticated) else None,
        )
        sesiones = Sesion.objects.filter(docente=docente, inicio__lt=fin, fin__gt=inicio).exclude(
            estado=Sesion.Estado.CANCELADA
        )
        for s in sesiones:
            SesionAfectada.objects.create(
                incidencia=inc, sesion=s, inicio_original=s.inicio,
                antelacion_min=int((s.inicio - momento).total_seconds() // 60),
            )
        if not sesiones:
            inc.estado = IncidenciaDocente.Estado.RESUELTA
            inc.save(update_fields=["estado"])
        urgentes = sum(1 for a in inc.afectadas.all() if a.urgente)
        registrar(usuario, "Registrar ausencia docente", inc,
                  f"{docente} · {len(sesiones)} sesiones afectadas ({urgentes} con < 12 h)")
    return inc


def docentes_disponibles(sesion: Sesion, inicio=None, fin=None, excluir=None):
    inicio = inicio or sesion.inicio
    fin = fin or sesion.fin
    candidatos = Docente.objects.filter(activo=True).filter(
        Q(niveles=sesion.nivel) | Q(niveles__isnull=True)
    ).distinct()
    if excluir:
        candidatos = candidatos.exclude(pk=excluir.pk)
    return [d for d in candidatos if not conflictos_docente(d, inicio, fin, excluir_ids=[sesion.pk])]


def _cerrar_si_resuelta(incidencia):
    if not incidencia.afectadas.filter(resolucion=SesionAfectada.Resolucion.PENDIENTE).exists():
        incidencia.estado = IncidenciaDocente.Estado.RESUELTA
        incidencia.save(update_fields=["estado"])


def _marcar_resuelta(afectada, resolucion, usuario, **extra):
    afectada.resolucion = resolucion
    afectada.aprobada_por = usuario if (usuario and usuario.is_authenticated) else None
    afectada.aprobada_en = ahora()
    for k, v in extra.items():
        setattr(afectada, k, v)
    afectada.save()
    _cerrar_si_resuelta(afectada.incidencia)


def resolver_sustitucion(afectada: SesionAfectada, sustituto: Docente, usuario=None):
    """T-05.2: la administrativa autoriza; se evita el solapamiento de profesores."""
    with transaction.atomic():
        afectada = SesionAfectada.objects.select_for_update().select_related("sesion", "incidencia").get(pk=afectada.pk)
        if afectada.resolucion != SesionAfectada.Resolucion.PENDIENTE:
            raise ReglaNegocioError("Esta sesión ya tiene una resolución registrada.")
        sesion = Sesion.objects.select_for_update().get(pk=afectada.sesion_id)
        if sustituto.pk == afectada.incidencia.docente_id:
            raise ReglaNegocioError("El sustituto no puede ser el docente ausente.")
        if sustituto not in docentes_disponibles(sesion):
            raise ReglaNegocioError(f"{sustituto} no está disponible o no imparte el nivel {sesion.nivel}.")
        anterior = sesion.docente
        sesion.docente = sustituto
        sesion.version += 1
        sesion.save()
        _marcar_resuelta(afectada, SesionAfectada.Resolucion.SUSTITUCION, usuario, sustituto=sustituto)
        registrar(usuario, "Sustitución docente", sesion, f"{anterior} → {sustituto}")
        if sesion.estado == Sesion.Estado.PUBLICADA:
            _avisar_cambio_sesion(sesion, cambio_docente=True, cambio_hora=False)
        notificar("Sustitución asignada", f"Se te ha asignado la clase «{sesion}» ({fmt(sesion.inicio)}).",
                  docente=sustituto)


def resolver_reprogramacion(afectada: SesionAfectada, nuevo_inicio, usuario=None, docente=None):
    with transaction.atomic():
        afectada = SesionAfectada.objects.select_for_update().select_related("sesion", "incidencia").get(pk=afectada.pk)
        if afectada.resolucion != SesionAfectada.Resolucion.PENDIENTE:
            raise ReglaNegocioError("Esta sesión ya tiene una resolución registrada.")
        sesion = Sesion.objects.select_for_update().get(pk=afectada.sesion_id)
        if nuevo_inicio <= ahora():
            raise ReglaNegocioError("La nueva fecha debe ser futura.")
        docente = docente or sesion.docente
        nuevo_fin = nuevo_inicio + (sesion.fin - sesion.inicio)
        conflictos = conflictos_docente(docente, nuevo_inicio, nuevo_fin, excluir_ids=[sesion.pk])
        if conflictos:
            raise ReglaNegocioError(" ".join(conflictos))
        anterior = sesion.inicio
        sesion.inicio, sesion.fin, sesion.docente = nuevo_inicio, nuevo_fin, docente
        sesion.version += 1
        sesion.save()
        _marcar_resuelta(afectada, SesionAfectada.Resolucion.REPROGRAMACION, usuario, nuevo_inicio=nuevo_inicio)
        registrar(usuario, "Reprogramación", sesion, f"{fmt(anterior)} → {fmt(nuevo_inicio)} con {docente}")
        if sesion.estado == Sesion.Estado.PUBLICADA:
            for r in sesion.reservas.filter(estado=Reserva.Estado.CONFIRMADA).select_related("cliente"):
                notificar(
                    "Clase reprogramada",
                    f"Por ausencia del docente, tu clase prevista el {fmt(anterior)} se traslada al "
                    f"{fmt(nuevo_inicio)} con {docente}. Si no puedes asistir, puedes cancelarla sin "
                    "penalización.",
                    cliente=r.cliente,
                )


def resolver_cancelacion(afectada: SesionAfectada, usuario=None):
    with transaction.atomic():
        afectada = SesionAfectada.objects.select_for_update().select_related("sesion", "incidencia").get(pk=afectada.pk)
        if afectada.resolucion != SesionAfectada.Resolucion.PENDIENTE:
            raise ReglaNegocioError("Esta sesión ya tiene una resolución registrada.")
        cancelar_sesion_por_centro(afectada.sesion, Sesion.MotivoCancelacion.AUSENCIA_DOCENTE, usuario)
        _marcar_resuelta(afectada, SesionAfectada.Resolucion.CANCELACION, usuario)


# ==========================================================================
# PD-06 · Cuotas, borradores y fechas de cobro
# ==========================================================================
def primer_dia(d: date) -> date:
    return d.replace(day=1)


def mes_siguiente(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


@transaction.atomic
def generar_cuotas(periodo: date, usuario=None):
    """T-06.1: una cuota por cliente activo y periodo (sin duplicados)."""
    periodo = primer_dia(periodo)
    creadas = omitidas = 0
    for c in Cliente.objects.filter(activo=True, modalidad__isnull=False).select_related("modalidad"):
        _, nueva = Cuota.objects.get_or_create(
            cliente=c, periodo=periodo,
            defaults={"modalidad": c.modalidad, "importe": c.modalidad.precio_mensual,
                      "fecha_cobro_prevista": periodo + timedelta(days=4)},
        )
        creadas += nueva
        omitidas += not nueva
    registrar(usuario, "Generar cuotas", None, f"Periodo {periodo:%m/%Y}: {creadas} creadas, {omitidas} ya existían")
    return creadas, omitidas


def marcar_pagada(cuota: Cuota, usuario=None, fecha=None):
    if cuota.estado == Cuota.Estado.PAGADA:
        raise ReglaNegocioError("La cuota ya figura como pagada.")
    cuota.estado = Cuota.Estado.PAGADA
    cuota.pagada_en = fecha or timezone.localdate()
    cuota.save()
    registrar(usuario, "Marcar cuota pagada", cuota, str(cuota))


def programar_cobro(cuotas, fecha: date, usuario=None):
    """T-06.3: solo calendario interno; NO se transmiten órdenes al banco."""
    hoy = timezone.localdate()
    if fecha < hoy:
        raise ReglaNegocioError("La fecha de cobro no puede ser anterior a hoy.")
    with transaction.atomic():
        n = 0
        for c in cuotas:
            if c.estado == Cuota.Estado.PAGADA:
                raise ReglaNegocioError(f"La cuota de {c.cliente} ya está pagada; no se reprograma.")
            if fecha > mes_siguiente(mes_siguiente(c.periodo)):
                raise ReglaNegocioError(f"Fecha demasiado alejada del periodo de la cuota de {c.cliente}.")
            anterior = c.fecha_cobro_prevista
            c.fecha_cobro_prevista = fecha
            c.save(update_fields=["fecha_cobro_prevista"])
            registrar(usuario, "Programar cobro", c, f"{anterior} → {fecha}")
            n += 1
    return n


def simular_remesa(periodo: date):
    """Agrupa cuotas pendientes por fecha prevista (simulación, sin envío al banco)."""
    grupos = {}
    for c in Cuota.objects.filter(periodo=primer_dia(periodo), estado=Cuota.Estado.PENDIENTE).select_related("cliente"):
        clave = c.fecha_cobro_prevista
        g = grupos.setdefault(clave, {"fecha": clave, "cuotas": [], "total": Decimal("0")})
        g["cuotas"].append(c)
        g["total"] += c.importe
    return sorted(grupos.values(), key=lambda g: (g["fecha"] is None, g["fecha"] or date.max))


def generar_borradores(periodo: date, usuario=None):
    """T-06.2: un borrador por cuota sin borrador previo. Verifica el recuento del lote."""
    periodo = primer_dia(periodo)
    with transaction.atomic():
        cuotas = list(
            Cuota.objects.select_for_update().filter(periodo=periodo, borrador__isnull=True)
            .select_related("cliente", "modalidad")
        )
        if not cuotas:
            raise ReglaNegocioError("No hay cuotas sin borrador en ese periodo.")
        lote = LoteFacturacion.objects.create(periodo=periodo, creado_por=usuario)
        prefijo = f"BORR-{periodo:%Y%m}-"
        ultimo = FacturaBorrador.objects.filter(referencia__startswith=prefijo).count()
        total = Decimal("0")
        for i, c in enumerate(cuotas, start=ultimo + 1):
            FacturaBorrador.objects.create(
                cuota=c, lote=lote, referencia=f"{prefijo}{i:04d}",
                concepto=f"{c.modalidad} · {periodo:%m/%Y}", importe=c.importe,
            )
            total += c.importe
        lote.num_borradores = lote.borradores.count()
        lote.total = total
        if lote.num_borradores != len(cuotas):  # control de omisiones / duplicados
            raise ReglaNegocioError("El lote no cuadra con las cuotas seleccionadas; se ha anulado.")
        lote.save()
        registrar(usuario, "Generar borradores", lote, f"{lote.num_borradores} borradores · {total} €")
    return lote


def exportar_lote_csv(lote: LoteFacturacion, destino):
    import csv

    w = csv.writer(destino, delimiter=";")
    w.writerow(["referencia", "cliente", "email", "concepto", "importe", "estado_cuota", "fecha_cobro_prevista",
                "AVISO"])
    for b in lote.borradores.select_related("cuota__cliente"):
        c = b.cuota
        w.writerow([b.referencia, str(c.cliente), c.cliente.email, b.concepto, f"{b.importe:.2f}",
                    c.get_estado_display(), c.fecha_cobro_prevista or "", "BORRADOR SIN VALIDEZ FISCAL"])


# --------------------------------------------------------------------------
# Precios: requieren visto bueno de dirección
# --------------------------------------------------------------------------
def solicitar_cambio_precio(modalidad: Modalidad, precio_nuevo, usuario):
    if precio_nuevo <= 0:
        raise ReglaNegocioError("El precio debe ser positivo.")
    if SolicitudCambioPrecio.objects.filter(modalidad=modalidad, estado=SolicitudCambioPrecio.Estado.PENDIENTE).exists():
        raise ReglaNegocioError("Ya hay una solicitud pendiente para esta modalidad.")
    s = SolicitudCambioPrecio.objects.create(
        modalidad=modalidad, precio_anterior=modalidad.precio_mensual, precio_nuevo=precio_nuevo,
        solicitada_por=usuario,
    )
    registrar(usuario, "Solicitar cambio de precio", s, f"{modalidad}: {modalidad.precio_mensual} → {precio_nuevo}")
    return s


def resolver_cambio_precio(solicitud: SolicitudCambioPrecio, aprobar: bool, usuario):
    from .models import Rol
    from .permisos import rol_de

    if rol_de(usuario) != Rol.DIRECCION:
        raise ReglaNegocioError("Solo dirección puede aprobar cambios de precio.")
    with transaction.atomic():
        s = SolicitudCambioPrecio.objects.select_for_update().get(pk=solicitud.pk)
        if s.estado != SolicitudCambioPrecio.Estado.PENDIENTE:
            raise ReglaNegocioError("La solicitud ya está resuelta.")
        s.estado = SolicitudCambioPrecio.Estado.APROBADA if aprobar else SolicitudCambioPrecio.Estado.RECHAZADA
        s.resuelta_por = usuario
        s.resuelta_en = ahora()
        s.save()
        if aprobar:
            s.modalidad.precio_mensual = s.precio_nuevo
            s.modalidad.save(update_fields=["precio_mensual"])
        registrar(usuario, "Resolver cambio de precio", s, s.get_estado_display())
    return s
