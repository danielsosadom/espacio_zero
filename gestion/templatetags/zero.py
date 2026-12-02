from django import template

register = template.Library()

COLORES = {
    "borrador": "secondary", "publicada": "success", "cancelada": "danger",
    "confirmada": "primary", "cancelada_centro": "warning", "asistida": "success",
    "no_asistida": "dark", "trasladada": "info",
    "disponible": "success", "usada": "secondary", "caducada": "dark", "anulada": "dark",
    "pendiente": "warning", "pagada": "success", "aprobada": "success", "rechazada": "danger",
    "abierta": "danger", "resuelta": "success",
    "sustitucion": "info", "reprogramacion": "primary", "cancelacion": "danger",
}


@register.filter
def color(valor):
    return COLORES.get(str(valor), "light")


@register.filter
def minutos_a_horas(m):
    if m is None:
        return "—"
    signo = "-" if m < 0 else ""
    h, mm = divmod(abs(int(m)), 60)
    return f"{signo}{h} h {mm:02d} min"


# --------------------------------------------------------------------------
# Utilidades de interfaz (usabilidad y accesibilidad)
# --------------------------------------------------------------------------
from django.urls import NoReverseMatch, reverse  # noqa: E402
from django.utils.html import format_html  # noqa: E402
from django.utils.http import url_has_allowed_host_and_scheme  # noqa: E402

def _seccion_actual(request):
    match = getattr(request, "resolver_match", None)
    return match.url_name if match else None


@register.simple_tag(takes_context=True)
def nav_link(context, nombre, texto, *extras, desplegable=False):
    """Enlace de menú que indica la página actual (aria-current) — WCAG 2.4.8 / Nielsen 1."""
    request = context.get("request")
    actual = _seccion_actual(request) if request else None
    activo = actual == nombre or actual in extras
    clase = "dropdown-item" if desplegable else "nav-link"
    if activo:
        return format_html('<a class="{} active" aria-current="page" href="{}">{}</a>', clase, reverse(nombre), texto)
    return format_html('<a class="{}" href="{}">{}</a>', clase, reverse(nombre), texto)


@register.simple_tag(takes_context=True)
def seccion_activa(context, *nombres):
    """Devuelve ' active' si la página actual pertenece al grupo de menú."""
    request = context.get("request")
    return " active" if request and _seccion_actual(request) in nombres else ""


@register.simple_tag(takes_context=True)
def url_volver(context, defecto="inicio"):
    """URL segura para «Volver/Cancelar» sin depender de JavaScript (Nielsen 3: control y libertad)."""
    request = context.get("request")
    if request is not None:
        candidato = request.GET.get("next") or request.POST.get("next") or request.META.get("HTTP_REFERER")
        if candidato and url_has_allowed_host_and_scheme(candidato, {request.get_host()}) \
                and candidato.split("?")[0] not in (request.build_absolute_uri(request.path), request.path):
            return candidato
    try:
        return reverse(defecto)
    except NoReverseMatch:
        return "/"


@register.inclusion_tag("gestion/_campo.html")
def campo(f, compacto=False):
    """Renderiza un campo con etiqueta, obligatoriedad, ayuda y error asociados."""
    return {"f": f, "compacto": compacto}
