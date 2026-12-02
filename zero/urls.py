from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from .sesiones import AccesoPorPerfil, PREFIJOS_POR_ROL

admin.site.site_header = "Zero Espacio Pilates · Administración técnica"

rutas_aplicacion = [
    path("acceso/", AccesoPorPerfil.as_view(), name="login"),
    path("salir/", auth_views.LogoutView.as_view(), name="logout"),
    path("", include("gestion.urls")),
]

urlpatterns = [
    path("admin/", admin.site.urls),
    path("acceso/<uuid:intento>/", AccesoPorPerfil.as_view(), name="login_intento"),
    *rutas_aplicacion,
]
rutas_por_ambito = {
    prefijo: (path(f"{prefijo}/", include(rutas_aplicacion)),)
    for prefijo in PREFIJOS_POR_ROL.values()
}
