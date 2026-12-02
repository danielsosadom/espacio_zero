from importlib import import_module
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.views import LoginView
from django.contrib.sessions.backends.signed_cookies import SessionStore as SesionDeAcceso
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


def _intento_de_acceso(request):
    if not request.path_info.startswith("/acceso/"):
        return None
    ruta = is_valid_path(request.path_info, settings.ROOT_URLCONF)
    if ruta and ruta.url_name == "login_intento":
        return ruta.kwargs["intento"]
    if ruta and ruta.url_name == "login" and request.method in ("GET", "HEAD"):
        return uuid4()
    return None


def _cookie_de_intento(intento):
    return _nombre_cookie(f"acceso_{intento.hex}")


def _ruta_de_intento(intento):
    return reverse("login_intento", kwargs={"intento": intento}, urlconf=settings.ROOT_URLCONF)


class SesionesPorPerfilMiddleware(SessionMiddleware):
    def process_request(self, request):
        ambito = request.ambito_sesion = ambito_de_ruta(request.path_info)
        intento = request.intento_acceso = _intento_de_acceso(request)
        request.acceso_completado = False
        if intento:
            # El formulario guarda su token CSRF en una cookie propia hasta obtener una sesión autenticada.
            request.session = SesionDeAcceso(request.COOKIES.get(_cookie_de_intento(intento)))
            if request.method in ("GET", "HEAD"):
                request.session.set_expiry(0)
            return
        if not ambito:
            return super().process_request(request)
        request.urlconf = urlconf_de_ambito(ambito)
        request.session = self.SessionStore(request.COOKIES.get(_nombre_cookie(ambito)))

    def process_response(self, request, response):
        if intento := request.intento_acceso:
            nombre = _cookie_de_intento(intento)
            ruta = _ruta_de_intento(intento)
            if not request.acceso_completado:
                return self._procesar_cookie(request, response, nombre, ruta)
            response.delete_cookie(
                nombre, path=ruta, domain=settings.SESSION_COOKIE_DOMAIN, samesite=settings.SESSION_COOKIE_SAMESITE,
            )

        ambito = request.ambito_sesion
        if not ambito:
            return super().process_response(request, response)
        ruta = reverse("inicio", urlconf=urlconf_de_ambito(ambito))
        return self._procesar_cookie(request, response, _nombre_cookie(ambito), ruta)

    def _procesar_cookie(self, request, response, nombre, ruta):
        nombre_base = settings.SESSION_COOKIE_NAME
        cookies = request.COOKIES
        # Django comprueba la presencia de la cookie configurada para decidir si debe borrarla.
        request.COOKIES = cookies.copy()
        request.COOKIES.pop(nombre_base, None)
        if nombre in cookies:
            request.COOKIES[nombre_base] = cookies[nombre]
        try:
            response = super().process_response(request, response)
        finally:
            request.COOKIES = cookies

        cookie = response.cookies.pop(nombre_base, None)
        if cookie is not None:
            response.cookies[nombre] = cookie.value
            response.cookies[nombre].update(cookie)
            response.cookies[nombre]["path"] = ruta
        return response


class AccesoPorPerfil(LoginView):
    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        if intento := self.request.intento_acceso:
            contexto["accion_acceso"] = _ruta_de_intento(intento)
        return contexto

    def form_valid(self, form):
        ambito = PREFIJOS_POR_ROL.get(rol_de(form.get_user()), "")
        if self.request.intento_acceso or ambito != self.request.ambito_sesion:
            # El login de Django puede rotar o vaciar la sesión sobre la que opera.
            self.request.session = import_module(settings.SESSION_ENGINE).SessionStore()
            self.request.ambito_sesion = ambito
        respuesta = super().form_valid(form)
        self.request.acceso_completado = True
        return respuesta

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
