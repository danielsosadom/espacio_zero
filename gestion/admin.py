from django.contrib import admin

from . import models as m


@admin.register(m.Perfil)
class PerfilAdmin(admin.ModelAdmin):
    list_display = ("usuario", "rol")
    list_filter = ("rol",)


@admin.register(m.Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ("__str__", "email", "modalidad", "nivel", "activo")
    list_filter = ("nivel", "modalidad", "activo")
    search_fields = ("nombre", "apellidos", "email")


@admin.register(m.Sesion)
class SesionAdmin(admin.ModelAdmin):
    list_display = ("__str__", "docente", "nivel", "estado", "capacidad", "version")
    list_filter = ("estado", "docente", "nivel")
    date_hierarchy = "inicio"


@admin.register(m.Reserva)
class ReservaAdmin(admin.ModelAdmin):
    list_display = ("cliente", "sesion", "estado", "origen")
    list_filter = ("estado", "origen")


@admin.register(m.Recuperacion)
class RecuperacionAdmin(admin.ModelAdmin):
    list_display = ("cliente", "sesion_origen", "motivo", "estado", "caduca_en")
    list_filter = ("motivo", "estado")


@admin.register(m.RegistroCambio)
class RegistroCambioAdmin(admin.ModelAdmin):
    list_display = ("fecha", "usuario", "accion", "objeto", "objeto_id")
    search_fields = ("accion", "detalle")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


for modelo in (m.Politica, m.Nivel, m.Modalidad, m.SolicitudCambioPrecio, m.Docente, m.Grupo, m.Festivo,
               m.IncidenciaDocente, m.SesionAfectada, m.Notificacion, m.Cuota, m.LoteFacturacion, m.FacturaBorrador):
    admin.site.register(modelo)
