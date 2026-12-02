from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.inicio, name="inicio"),
    # Agenda
    path("agenda/", v.agenda, name="agenda"),
    path("sesiones/", v.sesiones_gestion, name="sesiones_gestion"),
    path("sesiones/generar/", v.generar_sesiones, name="generar_sesiones"),
    path("sesiones/cierre/", v.cierre_centro, name="cierre_centro"),
    path("sesiones/cambio-masivo/", v.cambio_masivo, name="cambio_masivo"),
    path("sesiones/<int:pk>/", v.sesion_detalle, name="sesion_detalle"),
    path("sesiones/<int:pk>/cancelar/", v.sesion_cancelar, name="sesion_cancelar"),
    path("ocupacion/", v.ocupacion, name="ocupacion"),
    # Clientes y grupos
    path("clientes/", v.clientes, name="clientes"),
    path("clientes/nuevo/", v.cliente_editar, name="cliente_nuevo"),
    path("clientes/<int:pk>/", v.cliente_detalle, name="cliente_detalle"),
    path("clientes/<int:pk>/editar/", v.cliente_editar, name="cliente_editar"),
    path("clientes/<int:pk>/valorar/", v.cliente_valorar, name="cliente_valorar"),
    path("grupos/", v.grupos, name="grupos"),
    path("grupos/nuevo/", v.grupo_editar, name="grupo_nuevo"),
    path("grupos/<int:pk>/", v.grupo_detalle, name="grupo_detalle"),
    path("grupos/<int:pk>/editar/", v.grupo_editar, name="grupo_editar"),
    # Reservas y recuperaciones
    path("mis-reservas/", v.mis_reservas, name="mis_reservas"),
    path("reservas/<int:pk>/cancelar/", v.reserva_cancelar, name="reserva_cancelar"),
    path("reservas/<int:pk>/trasladar/", v.reserva_trasladar, name="reserva_trasladar"),
    path("recuperaciones/<int:pk>/usar/", v.recuperacion_usar, name="recuperacion_usar"),
    path("creditos-pendientes/", v.creditos_pendientes, name="creditos_pendientes"),
    path("avisos/", v.notificaciones, name="notificaciones"),
    path("festivos/", v.festivos, name="festivos"),
    # Incidencias docentes
    path("incidencias/", v.incidencias, name="incidencias"),
    path("incidencias/nueva/", v.incidencia_nueva, name="incidencia_nueva"),
    path("incidencias/<int:pk>/", v.incidencia_detalle, name="incidencia_detalle"),
    path("afectadas/<int:pk>/<str:accion>/", v.afectada_resolver, name="afectada_resolver"),
    # Administración
    path("cuotas/", v.cuotas, name="cuotas"),
    path("lotes/<int:pk>/", v.lote_detalle, name="lote_detalle"),
    path("lotes/<int:pk>/csv/", v.lote_csv, name="lote_csv"),
    path("borradores/<int:pk>/", v.borrador_ver, name="borrador_ver"),
    path("precios/", v.precios, name="precios"),
    path("politicas/", v.politicas, name="politicas"),
    path("auditoria/", v.auditoria, name="auditoria"),
    path("permisos/", v.matriz_permisos, name="matriz_permisos"),
    path("ayuda/", v.ayuda, name="ayuda"),
]
