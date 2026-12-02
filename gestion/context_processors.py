from django.conf import settings
from django.urls import reverse

from .models import Notificacion, Rol, SolicitudCambioPrecio
from .permisos import rol_de


def rol(request):
    r = rol_de(request.user)
    ctx = {"rol": r, "rol_nombre": Rol(r).label if r else "sin rol", "Rol": Rol, "es_staff": r in (Rol.DIRECCION, Rol.ADMINISTRACION)}
    if request.user.is_authenticated:
        ctx["acceso_general"] = reverse("login", urlconf=settings.ROOT_URLCONF)
    if r == Rol.CLIENTE and hasattr(request.user, "cliente"):
        ctx["avisos_sin_leer"] = Notificacion.objects.filter(cliente=request.user.cliente, leida=False).count()
    if r == Rol.DIRECCION:
        ctx["precios_pendientes"] = SolicitudCambioPrecio.objects.filter(
            estado=SolicitudCambioPrecio.Estado.PENDIENTE
        ).count()
    return ctx
