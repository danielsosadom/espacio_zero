from .models import Notificacion, Rol, SolicitudCambioPrecio
from .permisos import rol_de


def rol(request):
    r = rol_de(request.user)
    ctx = {"rol": r, "rol_nombre": Rol(r).label if r else "sin rol", "Rol": Rol, "es_staff": r in (Rol.DIRECCION, Rol.ADMINISTRACION)}
    if r == Rol.CLIENTE and hasattr(request.user, "cliente"):
        ctx["avisos_sin_leer"] = Notificacion.objects.filter(cliente=request.user.cliente, leida=False).count()
    if r == Rol.DIRECCION:
        ctx["precios_pendientes"] = SolicitudCambioPrecio.objects.filter(
            estado=SolicitudCambioPrecio.Estado.PENDIENTE
        ).count()
    return ctx
