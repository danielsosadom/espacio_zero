from urllib.parse import urlsplit, urlunsplit

from django.conf import settings
from django.contrib.auth.views import LoginView
from django.contrib.sessions.middleware import SessionMiddleware
from django.urls import get_script_prefix, is_valid_path, reverse

from gestion.models import Rol
from gestion.permisos import rol_de


PREFIJOS_POR_ROL = {Rol.CLIENTE: "cliente", Rol.DOCENTE: "profesor"}


def ambito_de_ruta(ruta):
    prefijo = ruta.lstrip("/").partition("/")[0]
    return prefijo if prefijo in PREFIJOS_POR_ROL.values() else ""


def urlconf_de_ambito(ambito):
    if ambito:
        from .urls import rutas_por_ambito

        return rutas_por_ambito[ambito]
    return settings.ROOT_URLCONF


def _nombre_cookie(ambito):
    return f"{settings.SESSION_COOKIE_NAME}_{ambito}"


class SesionesPorPerfilMiddleware(SessionMiddleware):
    def process_request(self, request):
        ambito = request.ambito_sesion = ambito_de_ruta(request.path_info)
        if not ambito:
            return super().process_request(request)
        request.urlconf = urlconf_de_ambito(ambito)
        request.session = self.SessionStore(request.COOKIES.get(_nombre_cookie(ambito)))

    def process_response(self, request, response):
        ambito = request.ambito_sesion
        if not ambito:
            return super().process_response(request, response)

        nombre_base = settings.SESSION_COOKIE_NAME
        nombre_perfil = _nombre_cookie(ambito)
        cookies = request.COOKIES
        # Django comprueba la presencia de la cookie para decidir si debe borrarla al salir.
        request.COOKIES = cookies.copy()
        request.COOKIES.pop(nombre_base, None)
        if nombre_perfil in cookies:
            request.COOKIES[nombre_base] = cookies[nombre_perfil]
        try:
            response = super().process_response(request, response)
        finally:
            request.COOKIES = cookies

        cookie = response.cookies.pop(nombre_base, None)
        if cookie is not None:
            response.cookies[nombre_perfil] = cookie.value
            response.cookies[nombre_perfil].update(cookie)
            response.cookies[nombre_perfil]["path"] = reverse("inicio", urlconf=urlconf_de_ambito(ambito))
        return response


class AccesoPorPerfil(LoginView):
    def form_valid(self, form):
        ambito = PREFIJOS_POR_ROL.get(rol_de(form.get_user()), "")
        if ambito != self.request.ambito_sesion:
            # El login de Django puede rotar o vaciar la sesión sobre la que opera.
            self.request.session = self.request.session.__class__()
            self.request.ambito_sesion = ambito
        return super().form_valid(form)

    def get_success_url(self):
        ambito = self.request.ambito_sesion
        urlconf = urlconf_de_ambito(ambito)
        inicio = reverse("inicio", urlconf=urlconf)
        siguiente = self.get_redirect_url()
        if not siguiente:
            return inicio

        partes = urlsplit(siguiente)
        raiz = get_script_prefix()
        if not partes.path.startswith(raiz) or partes.path.startswith("//"):
            return inicio
        ruta = partes.path[len(raiz):]
        ambito_siguiente = ambito_de_ruta(ruta)
        if ambito_siguiente == ambito:
            return siguiente
        if ambito and not ambito_siguiente and is_valid_path(f"/{ambito}/{ruta}", urlconf):
            return urlunsplit(("", "", inicio + ruta, partes.query, partes.fragment))
        return inicio
