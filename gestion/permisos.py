"""
Control de acceso por rol (RBAC) · T-02.2.

Matriz recurso → acción → roles. Los permisos se comprueban por operación
(decorador en cada vista) y, además, por objeto dentro de las vistas
(un cliente solo accede a lo suyo; un docente solo a sus sesiones/alumnos).
"""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .models import Rol

D, A, P, C = Rol.DIRECCION, Rol.ADMINISTRACION, Rol.DOCENTE, Rol.CLIENTE

MATRIZ = {
    "agenda": {
        "ver_todo": {D, A},
        "ver_propia": {P},
        "ver_publicada": {C},
        "generar_borradores": {A, D},
        "publicar": {A, D},
        "edicion_masiva": {A, D},
        "cancelar_sesion": {A, D},
        "registrar_asistencia": {A, D, P},
    },
    "reservas": {
        "gestionar_todas": {A, D},
        "gestionar_propias": {C},
        "trasladar": {A, D, C},
        "cancelar": {A, D, C},
        "usar_recuperacion": {A, D, C},
        "conceder_credito": {A, D},
    },
    "clientes": {
        "ver_todos": {A, D},
        "ver_asignados": {P},
        "editar": {A, D},
        "valorar_nivel": {A, D, P},
    },
    "grupos": {"ver": {A, D}, "editar": {A, D}},
    "festivos": {"gestionar": {A, D}},
    "incidencias": {"registrar": {A, D, P}, "resolver": {A, D}, "ver": {A, D}},
    "ocupacion": {"ver_alertas": {A, D}},
    "cuotas": {"ver": {A, D}, "gestionar": {A, D}},
    "facturacion": {"generar_borradores": {A, D}, "exportar": {A, D}},
    "precios": {"solicitar_cambio": {A, D}, "aprobar_cambio": {D}},
    "politicas": {"ver": {A, D}, "editar": {D}},
    "auditoria": {"ver": {A, D}},
}


def rol_de(usuario):
    if not usuario or not usuario.is_authenticated:
        return None
    if usuario.is_superuser and not hasattr(usuario, "perfil"):
        return Rol.DIRECCION
    perfil = getattr(usuario, "perfil", None)
    return perfil.rol if perfil else None


def puede(usuario, recurso, accion):
    rol = rol_de(usuario)
    return rol is not None and rol in MATRIZ.get(recurso, {}).get(accion, set())


def permiso(recurso, *acciones):
    """Decorador: exige que el rol tenga al menos una de las acciones indicadas."""

    def deco(vista):
        @wraps(vista)
        @login_required
        def envoltura(request, *args, **kwargs):
            if not any(puede(request.user, recurso, a) for a in acciones):
                raise PermissionDenied("Tu perfil no tiene acceso a esta operación.")
            return vista(request, *args, **kwargs)

        return envoltura

    return deco


def es_staff_centro(usuario):
    return rol_de(usuario) in (D, A)
