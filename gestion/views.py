import json
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from . import services as sv
from .forms import (
    AsignarGrupoForm,
    CambioMasivoForm,
    CambioPrecioForm,
    ClienteForm,
    ConfirmarCierreForm,
    FechaCierreForm,
    FestivoForm,
    FiltroSesionesForm,
    GenerarSesionesForm,
    GrupoForm,
    IncidenciaForm,
    PeriodoForm,
    PoliticaForm,
    ProgramarCobroForm,
    ReprogramacionForm,
    SustitucionForm,
    ValoracionForm,
)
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
    Recuperacion,
    RegistroCambio,
    Reserva,
    Rol,
    Sesion,
    SesionAfectada,
    SolicitudCambioPrecio,
)
from .permisos import MATRIZ, es_staff_centro, permiso, puede, rol_de


# ==========================================================================
# Utilidades de acceso por objeto
# ==========================================================================
def _cliente_actual(request):
    c = getattr(request.user, "cliente", None)
    if c is None:
        raise PermissionDenied("Tu usuario no está vinculado a una ficha de cliente.")
    return c


def _docente_actual(request):
    d = getattr(request.user, "docente", None)
    if d is None:
        raise PermissionDenied("Tu usuario no está vinculado a una ficha de docente.")
    return d


def _check_reserva(request, reserva):
    """Cliente: solo sus reservas. Dirección/administración: todas."""
    if es_staff_centro(request.user):
        return
    if rol_de(request.user) == Rol.CLIENTE and reserva.cliente.usuario_id == request.user.pk:
        return
    raise PermissionDenied("No puedes gestionar reservas de otras personas.")


def _check_sesion(request, sesion):
    rol = rol_de(request.user)
    if rol in (Rol.DIRECCION, Rol.ADMINISTRACION):
        return
    if rol == Rol.DOCENTE and sesion.docente.usuario_id == request.user.pk and sesion.estado != Sesion.Estado.BORRADOR:
        return
    raise PermissionDenied("No tienes acceso a esta sesión.")


def _volver(request, defecto="inicio"):
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and nxt.startswith("/"):
        return redirect(nxt)
    return redirect(defecto)


def _lunes(d):
    return d - timedelta(days=d.weekday())


# ==========================================================================
# Inicio
# ==========================================================================
@login_required
def inicio(request):
    rol = rol_de(request.user)
    hoy = timezone.localdate()
    ctx = {"hoy": hoy}
    if rol in (Rol.DIRECCION, Rol.ADMINISTRACION):
        ini, _ = sv.rango_dia(hoy)
        ctx.update(
            sesiones_hoy=Sesion.objects.filter(inicio__gte=ini, inicio__lt=ini + timedelta(days=1))
            .exclude(estado=Sesion.Estado.BORRADOR).select_related("grupo", "docente"),
            borradores=Sesion.objects.filter(estado=Sesion.Estado.BORRADOR).count(),
            baja_ocupacion=len(sv.sesiones_baja_ocupacion()),
            incidencias_abiertas=IncidenciaDocente.objects.filter(estado=IncidenciaDocente.Estado.ABIERTA).count(),
            creditos_pendientes=sv.reservas_pendientes_de_credito().count(),
            clientes_activos=Cliente.objects.filter(activo=True).count(),
            sin_valorar=Cliente.objects.filter(activo=True, nivel__isnull=True).count(),
            cuotas_pendientes=Cuota.objects.filter(estado=Cuota.Estado.PENDIENTE, periodo__lte=hoy)
            .aggregate(n=Count("id"), total=Sum("importe")),
            precios_pend=SolicitudCambioPrecio.objects.filter(estado=SolicitudCambioPrecio.Estado.PENDIENTE).count(),
            ultimos_cambios=RegistroCambio.objects.select_related("usuario")[:8],
        )
        return render(request, "gestion/inicio_staff.html", ctx)
    if rol == Rol.DOCENTE:
        d = _docente_actual(request)
        ctx.update(
            docente=d,
            proximas=Sesion.objects.filter(docente=d, inicio__gte=timezone.now())
            .exclude(estado=Sesion.Estado.BORRADOR).select_related("grupo")[:12],
            grupos=d.grupos.filter(activo=True).annotate(n=Count("miembros")),
        )
        return render(request, "gestion/inicio_docente.html", ctx)
    if rol == Rol.CLIENTE:
        return redirect("mis_reservas")
    raise PermissionDenied("Tu usuario no tiene un perfil asignado. Contacta con administración.")


# ==========================================================================
# Agenda (vista semanal según rol)
# ==========================================================================
@permiso("agenda", "ver_todo", "ver_propia", "ver_publicada")
def agenda(request):
    try:
        ref = datetime.strptime(request.GET.get("semana", ""), "%Y-%m-%d").date()
    except ValueError:
        ref = timezone.localdate()
    lunes = _lunes(ref)
    ini = sv.local_aware(lunes, datetime.min.time())
    fin = ini + timedelta(days=7)
    qs = sv.sesiones_visibles_para(request.user).filter(inicio__gte=ini, inicio__lt=fin).annotate(
        ocupadas=Count("reservas", filter=Q(reservas__estado__in=Reserva.ESTADOS_ACTIVOS))
    )
    cliente = None
    mis_sesiones = set()
    if rol_de(request.user) == Rol.CLIENTE:
        cliente = _cliente_actual(request)
        if cliente.nivel_id:
            qs = qs.filter(nivel=cliente.nivel)
        else:
            qs = qs.none()
        mis_sesiones = set(
            Reserva.objects.filter(cliente=cliente, estado__in=Reserva.ESTADOS_ACTIVOS).values_list("sesion_id", flat=True)
        )
    dias = []
    for i in range(6):
        d = lunes + timedelta(days=i)
        dias.append({"fecha": d, "sesiones": [s for s in qs if timezone.localtime(s.inicio).date() == d]})
    return render(request, "gestion/agenda.html", {
        "dias": dias, "lunes": lunes, "anterior": lunes - timedelta(days=7), "siguiente": lunes + timedelta(days=7),
        "cliente": cliente, "mis_sesiones": mis_sesiones,
        "festivos": {f.fecha: f for f in Festivo.objects.filter(fecha__gte=lunes, fecha__lt=lunes + timedelta(days=7))},
    })


@permiso("agenda", "ver_todo", "ver_propia")
def sesion_detalle(request, pk):
    sesion = get_object_or_404(Sesion.objects.select_related("grupo", "docente", "nivel"), pk=pk)
    _check_sesion(request, sesion)
    if request.method == "POST" and puede(request.user, "agenda", "registrar_asistencia"):
        with transaction.atomic():
            sesion = get_object_or_404(Sesion.objects.select_for_update(), pk=pk)
            _check_sesion(request, sesion)
            if sesion.estado == Sesion.Estado.CANCELADA:
                messages.error(request, "La sesión está cancelada. La asistencia ya no se puede modificar.")
                return redirect("sesion_detalle", pk=pk)
            for r in sesion.reservas_activas:
                val = request.POST.get(f"asistencia_{r.pk}")
                if val in Reserva.ESTADOS_ACTIVOS and r.estado != val:
                    r.estado = val
                    r.save(update_fields=["estado"])
            sv.registrar(request.user, "Registrar asistencia", sesion)
        messages.success(request, "Asistencia guardada.")
        return redirect("sesion_detalle", pk=pk)
    return render(request, "gestion/sesion_detalle.html", {
        "sesion": sesion,
        "reservas": sesion.reservas.select_related("cliente").order_by("estado", "cliente__nombre"),
        "afectaciones": sesion.afectaciones.select_related("incidencia"),
        "cambios": RegistroCambio.objects.filter(objeto="Sesion", objeto_id=str(sesion.pk))[:20],
        "puede_asistencia": puede(request.user, "agenda", "registrar_asistencia") and sesion.estado != Sesion.Estado.CANCELADA,
    })


@require_POST
@permiso("agenda", "cancelar_sesion")
def sesion_cancelar(request, pk):
    sesion = get_object_or_404(Sesion, pk=pk)
    motivo = request.POST.get("motivo", Sesion.MotivoCancelacion.OTRO)
    try:
        afectados = sv.cancelar_sesion_por_centro(sesion, motivo, request.user)
        messages.success(request, f"Sesión cancelada. Reservas compensadas: {len(afectados)}.")
    except sv.ReglaNegocioError as e:
        messages.error(request, str(e))
    return _volver(request, "agenda")


@require_http_methods(["GET", "POST"])
@permiso("agenda", "cancelar_sesion")
def cierre_centro(request):
    if request.method == "POST":
        confirmacion = ConfirmarCierreForm(request.POST)
        if not confirmacion.is_valid():
            messages.error(request, "Vuelve a consultar las sesiones antes de confirmar el cierre.")
            return redirect("cierre_centro")
        fecha = confirmacion.cleaned_data["fecha"]
        try:
            sesiones, reservas = sv.cerrar_centro(fecha, confirmacion.cleaned_data["versiones"], request.user)
            messages.success(request, f"Cierre registrado. Sesiones canceladas: {sesiones}. Reservas compensadas: {reservas}.")
        except sv.ReglaNegocioError as e:
            messages.error(request, str(e))
        return redirect(f"{_url('cierre_centro')}?fecha={fecha.isoformat()}")

    form = FechaCierreForm(request.GET if "fecha" in request.GET else None, initial={"fecha": timezone.localdate()})
    contexto = {"form": form}
    if form.is_valid():
        fecha = form.cleaned_data["fecha"]
        es_festivo = Festivo.objects.filter(fecha=fecha).exists()
        contexto.update(fecha=fecha, es_festivo=es_festivo)
        if not es_festivo:
            sesiones = list(sv.sesiones_para_cierre(fecha).select_related("grupo", "docente").annotate(
                ocupadas=Count("reservas", filter=Q(reservas__estado__in=Reserva.ESTADOS_ACTIVOS)),
            ))
            contexto.update(
                sesiones=sesiones,
                reservas=sum(s.ocupadas for s in sesiones),
                versiones=json.dumps({s.pk: s.version for s in sesiones}),
            )
    return render(request, "gestion/cierre_centro.html", contexto)


# --------------------------------------------------------------------------
# Gestión de sesiones: borradores, publicación y edición masiva
# --------------------------------------------------------------------------
def _filtrar_sesiones(form):
    qs = Sesion.objects.select_related("grupo", "docente", "nivel").annotate(
        ocupadas=Count("reservas", filter=Q(reservas__estado__in=Reserva.ESTADOS_ACTIVOS))
    )
    if not form.is_valid():
        return qs.filter(inicio__gte=timezone.now())[:200]
    d = form.cleaned_data
    if d.get("desde"):
        qs = qs.filter(inicio__gte=sv.local_aware(d["desde"], datetime.min.time()))
    else:
        qs = qs.filter(inicio__gte=timezone.now() - timedelta(hours=2))
    if d.get("hasta"):
        qs = qs.filter(inicio__lt=sv.local_aware(d["hasta"], datetime.min.time()) + timedelta(days=1))
    if d.get("grupo"):
        qs = qs.filter(grupo=d["grupo"])
    if d.get("docente"):
        qs = qs.filter(docente=d["docente"])
    if d.get("estado"):
        qs = qs.filter(estado=d["estado"])
    sesiones = list(qs[:500])
    if d.get("dia_semana") is not None:
        sesiones = [s for s in sesiones if timezone.localtime(s.inicio).weekday() == d["dia_semana"]]
    if d.get("hora_desde"):
        sesiones = [s for s in sesiones if timezone.localtime(s.inicio).time() >= d["hora_desde"]]
    if d.get("hora_hasta"):
        sesiones = [s for s in sesiones if timezone.localtime(s.inicio).time() <= d["hora_hasta"]]
    return sesiones


@permiso("agenda", "edicion_masiva", "publicar")
def sesiones_gestion(request):
    form = FiltroSesionesForm(request.GET or None)
    if request.method == "POST":
        ids = [int(x) for x in request.POST.getlist("sesion") if x.isdigit()]
        accion = request.POST.get("accion")
        if not ids:
            messages.warning(request, "No has seleccionado ninguna sesión.")
        elif accion == "publicar":
            n = sv.publicar_sesiones(Sesion.objects.filter(pk__in=ids), request.user)
            messages.success(request, f"{n} sesiones publicadas (ya visibles para clientes).")
        elif accion == "editar":
            request.session["lote_ids"] = ids
            return redirect("cambio_masivo")
        return redirect(request.get_full_path())
    return render(request, "gestion/sesiones_gestion.html", {"form": form, "sesiones": _filtrar_sesiones(form)})


@permiso("agenda", "edicion_masiva")
def cambio_masivo(request):
    ids = request.session.get("lote_ids") or []
    if not ids:
        messages.warning(request, "Selecciona primero las sesiones a modificar.")
        return redirect("sesiones_gestion")
    form = CambioMasivoForm(request.POST or None)
    propuestas = None
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        kwargs = dict(nuevo_docente=d["nuevo_docente"], nueva_hora=d["nueva_hora"], nueva_duracion=d["nueva_duracion"])
        if request.POST.get("accion") == "aplicar":
            versiones = {}
            for k, v in request.POST.items():
                if k.startswith("v_"):
                    versiones[int(k[2:])] = int(v)
            try:
                cambiadas = sv.aplicar_cambio_masivo(ids, versiones, usuario=request.user, **kwargs)
                request.session.pop("lote_ids", None)
                messages.success(request, f"Lote aplicado: {len(cambiadas)} sesiones modificadas en una sola operación.")
                return redirect("sesiones_gestion")
            except sv.CambioMasivoError as e:
                messages.error(request, str(e))
                propuestas = e.propuestas
            except sv.ReglaNegocioError as e:
                messages.error(request, str(e))
        if propuestas is None:
            propuestas = sv.previsualizar_cambio_masivo(ids, **kwargs)
    sesiones = Sesion.objects.filter(pk__in=ids).select_related("grupo", "docente")
    return render(request, "gestion/cambio_masivo.html", {
        "form": form, "sesiones": sesiones, "propuestas": propuestas,
        "hay_conflictos": bool(propuestas) and any(p.conflictos for p in propuestas),
    })


@permiso("agenda", "generar_borradores")
def generar_sesiones(request):
    form = GenerarSesionesForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        desde, hasta = form.cleaned_data["desde"], form.cleaned_data["hasta"]
        total, ya_existian, resumen = 0, 0, []
        for g in form.cleaned_data["grupos"]:
            try:
                creadas, avisos = sv.generar_sesiones(g, desde, hasta, request.user)
            except sv.ReglaNegocioError as e:
                messages.error(request, f"{g.nombre}: no se ha generado. {e}")
                continue
            dup = sum(1 for a in avisos if "ya existía" in a)
            total += len(creadas)
            ya_existian += dup
            resumen.append(f"{g.nombre}: {len(creadas)}")
            # Los conflictos sí se muestran uno a uno: requieren una decisión.
            for a in avisos:
                if "ya existía" not in a:
                    messages.warning(request, f"{g.nombre} · {a}")
        periodo = f"del {desde:%d/%m/%Y} al {hasta:%d/%m/%Y}"
        if total:
            messages.success(request, f"{total} sesiones creadas en borrador {periodo} "
                                      f"({len(resumen)} grupos). Revísalas y pulsa «Publicar» cuando estén listas.")
        else:
            messages.info(request, f"No se ha creado ninguna sesión nueva {periodo}.")
        if ya_existian:
            messages.info(request, f"{ya_existian} sesiones ya existían y no se han duplicado.")
        return redirect(f"{_url('sesiones_gestion')}?estado=borrador&desde={desde:%Y-%m-%d}&hasta={hasta:%Y-%m-%d}")
    grupos = list(form.fields["grupos"].queryset.order_by("nivel__orden", "dia_semana", "hora_inicio")
                  .annotate(n_miembros=Count("miembros", distinct=True)))
    seleccion = {str(x) for x in (form["grupos"].value() or [])}
    return render(request, "gestion/generar_sesiones.html", {
        "form": form, "grupos": grupos, "seleccion": seleccion,
        "niveles": list(dict.fromkeys(g.nivel.nombre for g in grupos)),
    })


def _url(nombre, *args):
    from django.urls import reverse
    return reverse(nombre, args=args)


@permiso("ocupacion", "ver_alertas")
def ocupacion(request):
    dias = {"7": 7, "30": 30}.get(request.GET.get("dias"), 14)
    return render(request, "gestion/ocupacion.html", {
        "sesiones": sv.sesiones_baja_ocupacion(hasta=timezone.now() + timedelta(days=dias)), "dias": dias,
    })


# ==========================================================================
# Clientes, valoración y grupos
# ==========================================================================
@permiso("clientes", "ver_todos", "ver_asignados")
def clientes(request):
    q = request.GET.get("q", "").strip()
    qs = Cliente.objects.select_related("nivel", "modalidad")
    if rol_de(request.user) == Rol.DOCENTE:
        d = _docente_actual(request)
        qs = qs.filter(Q(grupos__docente=d) | Q(reservas__sesion__docente=d)).distinct()
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(apellidos__icontains=q) | Q(email__icontains=q))
    if request.GET.get("sin_valorar"):
        qs = qs.filter(nivel__isnull=True)
    return render(request, "gestion/clientes.html", {"clientes": qs, "q": q})


def _check_cliente(request, cliente):
    rol = rol_de(request.user)
    if rol in (Rol.DIRECCION, Rol.ADMINISTRACION):
        return
    if rol == Rol.DOCENTE:
        d = _docente_actual(request)
        if cliente.grupos.filter(docente=d).exists() or cliente.reservas.filter(sesion__docente=d).exists():
            return
    raise PermissionDenied("No tienes acceso a este cliente.")


@permiso("clientes", "ver_todos", "ver_asignados")
def cliente_detalle(request, pk):
    cliente = get_object_or_404(Cliente.objects.select_related("nivel", "modalidad"), pk=pk)
    _check_cliente(request, cliente)
    staff = es_staff_centro(request.user)
    return render(request, "gestion/cliente_detalle.html", {
        "c": cliente,
        "proximas": cliente.reservas.filter(sesion__inicio__gte=timezone.now()).select_related("sesion__grupo", "sesion__docente"),
        "historial": cliente.reservas.filter(sesion__inicio__lt=timezone.now()).select_related("sesion__grupo")
        .order_by("-sesion__inicio")[:20],
        "recuperaciones": cliente.recuperaciones.select_related("sesion_origen__grupo", "reserva_destino__sesion") if staff else None,
        "cuotas": cliente.cuotas.all()[:12] if staff else None,
        "grupos": cliente.grupos.select_related("docente"),
    })


@permiso("clientes", "editar")
def cliente_editar(request, pk=None):
    cliente = get_object_or_404(Cliente, pk=pk) if pk else None
    form = ClienteForm(request.POST or None, instance=cliente)
    if request.method == "POST" and form.is_valid():
        c = form.save()
        sv.registrar(request.user, "Editar cliente" if pk else "Alta cliente", c, str(c))
        messages.success(request, "Cliente guardado.")
        return redirect("cliente_detalle", pk=c.pk)
    return render(request, "gestion/form.html", {"form": form, "titulo": "Editar cliente" if pk else "Nuevo cliente"})


@permiso("clientes", "valorar_nivel")
def cliente_valorar(request, pk):
    cliente = get_object_or_404(Cliente, pk=pk)
    inicial = {}
    if rol_de(request.user) == Rol.DOCENTE:
        inicial["valorado_por"] = _docente_actual(request)
    form = ValoracionForm(request.POST or None, instance=cliente, initial=inicial)
    if request.method == "POST" and form.is_valid():
        anterior = cliente.nivel
        c = form.save()
        sv.registrar(request.user, "Valoración de nivel", c, f"{anterior or 'sin nivel'} → {c.nivel}")
        if anterior and anterior != c.nivel and c.grupos.exclude(nivel=c.nivel).exists():
            messages.warning(request, "El cliente pertenece a grupos de otro nivel: revisa su asignación.")
        messages.success(request, f"Nivel de {c} registrado: {c.nivel}.")
        return redirect("cliente_detalle", pk=c.pk) if es_staff_centro(request.user) else redirect("clientes")
    return render(request, "gestion/form.html", {
        "form": form, "titulo": f"Valoración de nivel · {cliente}",
        "ayuda": "Regla confirmada: para entrar en grupo se requiere valoración de nivel.",
    })


@permiso("grupos", "ver")
def grupos(request):
    return render(request, "gestion/grupos.html", {
        "grupos": Grupo.objects.select_related("nivel", "docente").annotate(n=Count("miembros"))
    })


@permiso("grupos", "editar")
def grupo_editar(request, pk=None):
    grupo = get_object_or_404(Grupo, pk=pk) if pk else None
    form = GrupoForm(request.POST or None, instance=grupo)
    if request.method == "POST" and form.is_valid():
        g = form.save()
        sv.registrar(request.user, "Editar grupo" if pk else "Alta grupo", g, str(g))
        messages.success(request, "Grupo guardado. Los cambios afectan a las sesiones que se generen a partir de ahora; "
                                  "usa la edición masiva para sesiones ya creadas.")
        return redirect("grupo_detalle", pk=g.pk)
    return render(request, "gestion/form.html", {"form": form, "titulo": "Editar grupo" if pk else "Nuevo grupo"})


@permiso("grupos", "ver")
def grupo_detalle(request, pk):
    grupo = get_object_or_404(Grupo.objects.select_related("nivel", "docente"), pk=pk)
    form = AsignarGrupoForm(grupo, request.POST or None)
    if request.method == "POST" and puede(request.user, "grupos", "editar"):
        if "quitar" in request.POST:
            c = get_object_or_404(Cliente, pk=request.POST["quitar"])
            grupo.miembros.remove(c)
            sv.registrar(request.user, "Quitar de grupo", grupo, f"Cliente {c.pk} · {c}")
            messages.info(request, f"{c} ya no pertenece al grupo (sus reservas ya generadas se mantienen).")
            return redirect("grupo_detalle", pk=pk)
        if form.is_valid():
            try:
                sv.asignar_a_grupo(form.cleaned_data["cliente"], grupo, request.user)
                messages.success(request, "Cliente asignado. Se inscribirá en las sesiones que se generen.")
            except sv.ReglaNegocioError as e:
                messages.error(request, str(e))
            return redirect("grupo_detalle", pk=pk)
    return render(request, "gestion/grupo_detalle.html", {
        "g": grupo, "form": form, "miembros": grupo.miembros.select_related("modalidad", "nivel"),
        "proximas": grupo.sesiones.filter(inicio__gte=timezone.now())[:10],
    })


# ==========================================================================
# Reservas del cliente: cancelación (12 h), traslados y recuperaciones
# ==========================================================================
@permiso("reservas", "gestionar_propias")
def mis_reservas(request):
    c = _cliente_actual(request)
    momento = timezone.now()
    creditos = c.recuperaciones.select_related("sesion_origen__grupo")
    disponibles = Q(estado=Recuperacion.Estado.DISPONIBLE) & (Q(caduca_en__isnull=True) | Q(caduca_en__gt=momento))
    return render(request, "gestion/mis_reservas.html", {
        "c": c,
        "proximas": c.reservas.filter(sesion__inicio__gte=momento).select_related("sesion__grupo", "sesion__docente"),
        "recuperaciones": creditos.filter(disponibles),
        "historial_creditos": creditos.exclude(disponibles)[:10],
        "horas": Politica.HORAS_ANTELACION_CANCELACION,
        "avisos": c.notificaciones.all()[:5],
    })


@permiso("reservas", "cancelar")
def reserva_cancelar(request, pk):
    reserva = get_object_or_404(Reserva.objects.select_related("sesion", "cliente"), pk=pk)
    _check_reserva(request, reserva)
    if request.method == "POST":
        desde_centro = es_staff_centro(request.user)
        try:
            _, rec = sv.cancelar_reserva(reserva, request.user)
            aviso = "Reserva cancelada por el centro." if desde_centro else "Reserva cancelada."
            if rec and rec.vigente:
                sujeto = "El cliente tiene" if desde_centro else "Tienes"
                messages.success(request, f"{aviso} {sujeto} una recuperación disponible.")
            else:
                messages.warning(request, aviso)
        except sv.ReglaNegocioError as e:
            messages.error(request, str(e))
        destino = _url("cliente_detalle", reserva.cliente_id) if desde_centro else "mis_reservas"
        return _volver(request, destino)
    horas = Politica.HORAS_ANTELACION_CANCELACION
    antelacion = reserva.sesion.inicio - timezone.now()
    reprogramada = reserva.sesion.afectaciones.filter(resolucion=SesionAfectada.Resolucion.REPROGRAMACION).exists()
    return render(request, "gestion/reserva_cancelar.html", {
        "r": reserva, "horas": horas, "antelacion": antelacion, "reprogramada": reprogramada,
        "recuperable": antelacion >= timedelta(hours=horas),
        "h": int(antelacion.total_seconds() // 3600), "m": int(antelacion.total_seconds() % 3600 // 60),
    })


@permiso("reservas", "trasladar")
def reserva_trasladar(request, pk):
    reserva = get_object_or_404(Reserva.objects.select_related("sesion", "cliente"), pk=pk)
    _check_reserva(request, reserva)
    if request.method == "POST":
        destino = get_object_or_404(Sesion, pk=request.POST.get("destino"))
        try:
            sv.trasladar_reserva(reserva, destino, request.user)
            messages.success(request, f"Reserva trasladada a «{destino}».")
        except sv.ReglaNegocioError as e:
            messages.error(request, str(e))
            return redirect("reserva_trasladar", pk=pk)
        return _volver(request, "mis_reservas")
    return render(request, "gestion/elegir_sesion.html", {
        "titulo": f"Trasladar «{reserva.sesion}»",
        "ayuda": f"Solo se muestran sesiones publicadas de tu nivel ({reserva.cliente.nivel}) con plaza libre.",
        "sesiones": sv.sesiones_compatibles(reserva.cliente, excluir_sesion=reserva.sesion),
        "boton": "Trasladar aquí",
    })


@permiso("reservas", "usar_recuperacion")
def recuperacion_usar(request, pk):
    rec = get_object_or_404(Recuperacion.objects.select_related("cliente", "sesion_origen"), pk=pk)
    if not es_staff_centro(request.user) and rec.cliente.usuario_id != request.user.pk:
        raise PermissionDenied
    if request.method == "POST":
        destino = get_object_or_404(Sesion, pk=request.POST.get("destino"))
        try:
            sv.usar_recuperacion(rec, destino, request.user)
            messages.success(request, f"Recuperación reservada en «{destino}».")
        except sv.ReglaNegocioError as e:
            messages.error(request, str(e))
            return redirect("recuperacion_usar", pk=pk)
        return _volver(request, "mis_reservas")
    return render(request, "gestion/elegir_sesion.html", {
        "titulo": "Usar recuperación",
        "ayuda": f"Origen: «{rec.sesion_origen}» · {rec.get_motivo_display()}. Solo sesiones de tu nivel con plaza.",
        "sesiones": sv.sesiones_compatibles(rec.cliente), "boton": "Recuperar aquí",
    })


@login_required
def notificaciones(request):
    rol = rol_de(request.user)
    if rol == Rol.CLIENTE:
        c = _cliente_actual(request)
        qs = c.notificaciones.all()
        qs.filter(leida=False).update(leida=True)
    elif rol == Rol.DOCENTE:
        qs = _docente_actual(request).notificaciones.all()
    elif es_staff_centro(request.user):
        qs = Notificacion.objects.select_related("cliente", "docente")
    else:
        raise PermissionDenied
    return render(request, "gestion/notificaciones.html", {"avisos": Paginator(qs, 30).get_page(request.GET.get("p"))})


@permiso("reservas", "conceder_credito")
def creditos_pendientes(request):
    if request.method == "POST":
        r = get_object_or_404(Reserva, pk=request.POST.get("reserva"))
        try:
            sv.conceder_credito_centro(r, request.user)
            messages.success(request, f"Crédito concedido a {r.cliente}.")
        except sv.ReglaNegocioError as e:
            messages.error(request, str(e))
        return redirect("creditos_pendientes")
    creditos = Recuperacion.objects.select_related("cliente", "sesion_origen__grupo").order_by("-generada_en", "-pk")
    return render(request, "gestion/creditos_pendientes.html", {
        "reservas": sv.reservas_pendientes_de_credito(),
        "creditos": Paginator(creditos, 25).get_page(request.GET.get("p")),
    })


# ==========================================================================
# Festivos
# ==========================================================================
@permiso("festivos", "gestionar")
def festivos(request):
    form = FestivoForm(request.POST or None)
    if request.method == "POST":
        if "aplicar" in request.POST:
            f = get_object_or_404(Festivo, pk=request.POST["aplicar"])
            n, g = sv.aplicar_festivo(f, request.user)
            messages.success(request, f"Festivo aplicado: {n} sesiones canceladas, {g} recuperaciones generadas "
                                      "(solo clientes de 1 clase/semana en su día habitual).")
            return redirect("festivos")
        if form.is_valid():
            f = form.save()
            sv.registrar(request.user, "Alta festivo", f, str(f))
            messages.success(request, "Festivo registrado. Pulsa «Aplicar» para cancelar las clases de ese día.")
            return redirect("festivos")
    return render(request, "gestion/festivos.html", {"form": form, "festivos": Festivo.objects.all()})


# ==========================================================================
# PD-05 · Incidencias docentes
# ==========================================================================
@permiso("incidencias", "ver", "registrar")
def incidencias(request):
    qs = IncidenciaDocente.objects.select_related("docente").annotate(
        n=Count("afectadas"), pendientes=Count("afectadas", filter=Q(afectadas__resolucion="pendiente"))
    )
    if rol_de(request.user) == Rol.DOCENTE:
        qs = qs.filter(docente=_docente_actual(request))
    return render(request, "gestion/incidencias.html", {"incidencias": qs})


@permiso("incidencias", "registrar")
def incidencia_nueva(request):
    form = IncidenciaForm(request.POST or None)
    es_docente = rol_de(request.user) == Rol.DOCENTE
    if es_docente:
        d = _docente_actual(request)
        form.fields["docente"].queryset = Docente.objects.filter(pk=d.pk)
        form.fields["docente"].initial = d
    if request.method == "POST" and form.is_valid():
        x = form.cleaned_data
        try:
            inc = sv.registrar_incidencia(x["docente"], x["inicio"], x["fin"], x["motivo_operativo"], request.user)
        except sv.ReglaNegocioError as e:
            messages.error(request, str(e))
        else:
            urg = sum(1 for a in inc.afectadas.all() if a.urgente)
            messages.success(request, f"Ausencia registrada: {inc.afectadas.count()} sesiones afectadas"
                                      + (f", {urg} URGENTES (< 12 h)." if urg else "."))
            return redirect("incidencia_detalle", pk=inc.pk) if not es_docente else redirect("incidencias")
    return render(request, "gestion/form.html", {
        "form": form, "titulo": "Registrar ausencia docente",
        "ayuda": "Circuito distinto a la cancelación del cliente: la clase se sustituye, reprograma o cancela "
                 "por causa del centro y nunca se penaliza a los clientes.",
    })


@permiso("incidencias", "resolver")
def incidencia_detalle(request, pk):
    inc = get_object_or_404(IncidenciaDocente.objects.select_related("docente"), pk=pk)
    filas = []
    for a in inc.afectadas.select_related("sesion__grupo", "sesion__docente", "sustituto"):
        disp = sv.docentes_disponibles(a.sesion, excluir=inc.docente) if a.resolucion == "pendiente" else []
        filas.append({"a": a, "disponibles": disp, "form_sust": SustitucionForm(disp, prefix=f"s{a.pk}"),
                      "form_repro": ReprogramacionForm(prefix=f"r{a.pk}"),
                      "inscritos": a.sesion.reservas.filter(estado__in=Reserva.ESTADOS_ACTIVOS).count()})
    return render(request, "gestion/incidencia_detalle.html", {"inc": inc, "filas": filas})


@require_POST
@permiso("incidencias", "resolver")
def afectada_resolver(request, pk, accion):
    a = get_object_or_404(SesionAfectada.objects.select_related("sesion", "incidencia"), pk=pk)
    try:
        if accion == "sustituir":
            f = SustitucionForm(sv.docentes_disponibles(a.sesion, excluir=a.incidencia.docente), request.POST, prefix=f"s{a.pk}")
            if not f.is_valid():
                raise sv.ReglaNegocioError("Elige un sustituto disponible.")
            sv.resolver_sustitucion(a, f.cleaned_data["sustituto"], request.user)
            messages.success(request, "Sustitución aprobada y clientes informados del cambio de profesor.")
        elif accion == "reprogramar":
            f = ReprogramacionForm(request.POST, prefix=f"r{a.pk}")
            if not f.is_valid():
                raise sv.ReglaNegocioError("Indica una fecha y hora válidas.")
            sv.resolver_reprogramacion(a, f.cleaned_data["nuevo_inicio"], request.user, f.cleaned_data["docente"])
            messages.success(request, "Sesión reprogramada y clientes avisados.")
        elif accion == "cancelar":
            afectados = sv.resolver_cancelacion(a, request.user)
            messages.success(request, f"Sesión cancelada por el centro. Reservas compensadas: {len(afectados)}.")
        else:
            raise PermissionDenied
    except sv.ReglaNegocioError as e:
        messages.error(request, str(e))
    return redirect("incidencia_detalle", pk=a.incidencia_id)


# ==========================================================================
# PD-06 · Cuotas, borradores y cobros
# ==========================================================================
def _periodo_get(request):
    try:
        y, m = request.GET.get("periodo", "").split("-")
        return datetime(int(y), int(m), 1).date()
    except ValueError:
        return sv.primer_dia(timezone.localdate())


@permiso("cuotas", "ver")
def cuotas(request):
    periodo = _periodo_get(request)
    if request.method == "POST":
        accion = request.POST.get("accion", "")
        cuota_id = request.POST.get("cuota")
        if accion.startswith("pagada:"):  # el botón de cada fila lleva su cuota
            accion, cuota_id = accion.split(":", 1)
        try:
            if accion == "generar":
                c, o = sv.generar_cuotas(periodo, request.user)
                messages.success(request, f"{c} cuotas generadas ({o} ya existían, no se duplican).")
            elif accion == "pagada":
                if not (cuota_id or "").isdigit():
                    raise sv.ReglaNegocioError("No se ha indicado qué cuota marcar como pagada.")
                sv.marcar_pagada(get_object_or_404(Cuota, pk=cuota_id), request.user)
                messages.success(request, "Cuota marcada como pagada.")
            elif accion == "programar":
                f = ProgramarCobroForm(request.POST)
                ids = request.POST.getlist("sel")
                if not f.is_valid() or not ids:
                    raise sv.ReglaNegocioError("Selecciona cuotas y una fecha válida.")
                n = sv.programar_cobro(list(Cuota.objects.filter(pk__in=ids)), f.cleaned_data["fecha"], request.user)
                messages.success(request, f"Fecha prevista actualizada en {n} cuotas (calendario interno; no se envía nada al banco).")
            elif accion == "borradores":
                lote = sv.generar_borradores(periodo, request.user)
                messages.success(request, f"Lote creado: {lote.num_borradores} borradores ({lote.total} €).")
                return redirect("lote_detalle", pk=lote.pk)
        except sv.ReglaNegocioError as e:
            messages.error(request, str(e))
        return redirect(f"{_url('cuotas')}?periodo={periodo:%Y-%m}")
    qs = Cuota.objects.filter(periodo=periodo).select_related("cliente", "modalidad").order_by("cliente__apellidos")
    tot = qs.aggregate(total=Sum("importe"), pagado=Sum("importe", filter=Q(estado="pagada")))
    return render(request, "gestion/cuotas.html", {
        "periodo": periodo, "cuotas": qs, "tot": tot, "form_cobro": ProgramarCobroForm(),
        "remesa": sv.simular_remesa(periodo),
        "lotes": LoteFacturacion.objects.filter(periodo=periodo),
        "sin_borrador": qs.filter(borrador__isnull=True).count(),
    })


@permiso("facturacion", "generar_borradores")
def lote_detalle(request, pk):
    lote = get_object_or_404(LoteFacturacion, pk=pk)
    return render(request, "gestion/lote_detalle.html", {"lote": lote, "borradores": lote.borradores.select_related("cuota__cliente")})


@permiso("facturacion", "exportar")
def lote_csv(request, pk):
    lote = get_object_or_404(LoteFacturacion, pk=pk)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="borradores_{lote.periodo:%Y%m}_lote{lote.pk}.csv"'
    resp.write("﻿")
    sv.exportar_lote_csv(lote, resp)
    return resp


@permiso("facturacion", "exportar")
def borrador_ver(request, pk):
    b = get_object_or_404(FacturaBorrador.objects.select_related("cuota__cliente", "lote"), pk=pk)
    return render(request, "gestion/borrador.html", {"b": b})


# ==========================================================================
# Precios, políticas, auditoría y matriz de permisos
# ==========================================================================
@permiso("precios", "solicitar_cambio", "aprobar_cambio")
def precios(request):
    form = CambioPrecioForm(request.POST or None)
    if request.method == "POST":
        try:
            if "resolver" in request.POST:
                s = get_object_or_404(SolicitudCambioPrecio, pk=request.POST["resolver"])
                sv.resolver_cambio_precio(s, request.POST.get("aprobar") == "1", request.user)
                messages.success(request, "Solicitud resuelta.")
            elif form.is_valid():
                sv.solicitar_cambio_precio(form.cleaned_data["modalidad"], form.cleaned_data["precio_nuevo"], request.user)
                messages.success(request, "Solicitud enviada a dirección para su aprobación.")
        except sv.ReglaNegocioError as e:
            messages.error(request, str(e))
        return redirect("precios")
    return render(request, "gestion/precios.html", {
        "form": form, "modalidades": Modalidad.objects.all(),
        "solicitudes": SolicitudCambioPrecio.objects.select_related("modalidad", "solicitada_por", "resuelta_por")[:30],
        "puede_aprobar": puede(request.user, "precios", "aprobar_cambio"),
    })


@permiso("politicas", "ver")
def politicas(request):
    pol = Politica.actual()
    editable = puede(request.user, "politicas", "editar")
    form = PoliticaForm(request.POST or None, instance=pol)
    if not editable:
        for f in form.fields.values():
            f.disabled = True
    if request.method == "POST":
        if not editable:
            raise PermissionDenied
        if form.is_valid():
            p = form.save(commit=False)
            p.validada_en = timezone.now()
            p.save()
            sv.registrar(request.user, "Editar políticas", p,
                         f"Vencimiento desde {p.get_inicio_vigencia_recuperacion_display().lower()}, "
                         f"{p.caducidad_recuperacion_dias or 'un mes natural'}")
            messages.success(request, "Políticas actualizadas.")
            return redirect("politicas")
    return render(request, "gestion/politicas.html", {"form": form, "pol": pol, "editable": editable})


@permiso("auditoria", "ver")
def auditoria(request):
    qs = RegistroCambio.objects.select_related("usuario")
    if request.GET.get("q"):
        q = request.GET["q"]
        qs = qs.filter(Q(accion__icontains=q) | Q(detalle__icontains=q) | Q(objeto__icontains=q))
    return render(request, "gestion/auditoria.html", {"pagina": Paginator(qs, 50).get_page(request.GET.get("p"))})


@permiso("auditoria", "ver")
def matriz_permisos(request):
    roles = list(Rol)
    filas = [(rec, acc, [r in roles_ok for r in roles]) for rec, acciones in MATRIZ.items()
             for acc, roles_ok in acciones.items()]
    return render(request, "gestion/matriz.html", {"roles": roles, "filas": filas})


# ==========================================================================
# Ayuda (accesible también sin iniciar sesión)
# ==========================================================================
def ayuda(request):
    return render(request, "gestion/ayuda.html", {"horas": Politica.HORAS_ANTELACION_CANCELACION})
