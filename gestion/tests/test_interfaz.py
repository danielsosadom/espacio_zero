"""Pruebas de la norma de interfaz: WCAG 2.1 AA (criterios verificables) + heurísticas de Nielsen.

Recorre todas las pantallas con cada perfil y comprueba sobre el HTML generado:
  - 3.1.1  idioma de la página (lang="es")
  - 2.4.2  título de página descriptivo y propio
  - 1.3.1  un único <h1>, encabezados de tabla con scope, controles con etiqueta
  - 4.1.1  identificadores únicos
  - 4.1.2  botones y enlaces con nombre accesible
  - 2.4.1  enlace para saltar al contenido y región <main>
  - 3.2.2  sin envíos automáticos al cambiar un control (onchange)
  - Nielsen 3/5: sin JavaScript en línea ni enlaces «javascript:»; confirmación en acciones destructivas
"""
import io
import re
from html.parser import HTMLParser

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from gestion import models as m


class _Analizador(HTMLParser):
    VACIOS = {"input", "br", "hr", "img", "meta", "link", "source", "col", "area", "base", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang = None
        self.titulo = ""
        self._en_titulo = False
        self.h1 = 0
        self.ids = []
        self.labels_for = set()
        self.controles = []  # (tag, attrs, dentro_de_label)
        self.th_sin_scope = 0
        self.inline_js = []
        self.js_href = 0
        self.main = False
        self.saltar = False
        self.botones = []  # (attrs, texto)
        self._pila_boton = None
        self.enlaces = []
        self._pila_enlace = None
        self._label_abiertos = 0
        self.forms_peligrosos = []
        self._form_actual = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang = a.get("lang")
        if tag == "title":
            self._en_titulo = True
        if tag == "h1":
            self.h1 += 1
        if "id" in a:
            self.ids.append(a["id"])
        for k in a:
            if k.startswith("on"):
                self.inline_js.append(f"{tag}[{k}]")
        if tag == "a" and (a.get("href") or "").startswith("javascript:"):
            self.js_href += 1
        if tag == "a" and a.get("href") == "#contenido":
            self.saltar = True
        if tag == "main":
            self.main = True
        if tag == "label":
            self._label_abiertos += 1
            if a.get("for"):
                self.labels_for.add(a["for"])
        if tag in ("input", "select", "textarea"):
            self.controles.append((tag, a, self._label_abiertos > 0))
        if tag == "th" and "scope" not in a:
            self.th_sin_scope += 1
        if tag == "button":
            self._pila_boton = [a, ""]
        if tag == "a" and "href" in a:
            self._pila_enlace = [a, ""]
        if tag == "form":
            self._form_actual = a
        if tag == "button" and self._form_actual is not None:
            clase = a.get("class", "")
            if "btn-danger" in clase or "btn-outline-danger" in clase:
                self.forms_peligrosos.append((dict(self._form_actual), a))

    def handle_endtag(self, tag):
        if tag == "title":
            self._en_titulo = False
        if tag == "label":
            self._label_abiertos -= 1
        if tag == "button" and self._pila_boton:
            self.botones.append(tuple(self._pila_boton))
            self._pila_boton = None
        if tag == "a" and self._pila_enlace:
            self.enlaces.append(tuple(self._pila_enlace))
            self._pila_enlace = None
        if tag == "form":
            self._form_actual = None

    def handle_data(self, data):
        if self._en_titulo:
            self.titulo += data
        if self._pila_boton:
            self._pila_boton[1] += data
        if self._pila_enlace:
            self._pila_enlace[1] += data


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class NormaInterfaz(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("cargar_demo", stdout=io.StringIO())

    # ------------------------------------------------------------------
    def _urls(self, usuario):
        c = m.Cliente.objects.filter(usuario__isnull=False, nivel__isnull=False).first()
        if usuario in ("direccion", "admin"):
            nombres = ["inicio", "agenda", "sesiones_gestion", "generar_sesiones", "ocupacion", "cierre_centro", "clientes",
                       "cliente_nuevo", "grupos", "grupo_nuevo", "creditos_pendientes", "notificaciones", "festivos",
                       "incidencias", "incidencia_nueva", "cuotas", "precios", "politicas", "auditoria",
                       "matriz_permisos", "ayuda"]
            urls = [reverse(n) for n in nombres]
            urls += [reverse("sesion_detalle", args=[s.pk]) for s in m.Sesion.objects.all()[:2]]
            urls += [reverse("cliente_detalle", args=[c.pk]), reverse("cliente_editar", args=[c.pk]),
                     reverse("cliente_valorar", args=[c.pk]),
                     reverse("grupo_detalle", args=[m.Grupo.objects.first().pk]),
                     reverse("grupo_editar", args=[m.Grupo.objects.first().pk]),
                     reverse("incidencia_detalle", args=[m.IncidenciaDocente.objects.first().pk])]
            return urls
        if usuario == "docente1":
            return [reverse(n) for n in ("inicio", "agenda", "clientes", "incidencias", "incidencia_nueva",
                                         "notificaciones", "ayuda")]
        r = c.reservas.filter(estado="confirmada").order_by("-sesion__inicio").first()
        rec = m.Recuperacion.objects.filter(cliente=c).first()
        urls = [reverse(n) for n in ("mis_reservas", "agenda", "notificaciones", "ayuda")]
        urls += [reverse("reserva_cancelar", args=[r.pk]), reverse("reserva_trasladar", args=[r.pk])]
        if rec:
            urls.append(reverse("recuperacion_usar", args=[rec.pk]))
        return urls

    def _usuarios(self):
        c = m.Cliente.objects.filter(usuario__isnull=False, nivel__isnull=False).first()
        return [User.objects.get(username=u) for u in ("direccion", "admin", "docente1")] + [c.usuario]

    def _analizar(self, url):
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200, url)
        p = _Analizador()
        p.feed(resp.content.decode("utf-8"))
        return p

    def _comprobar(self, p, url):
        self.assertEqual(p.lang, "es", f"{url}: falta lang=es")
        self.assertTrue(p.titulo.strip() and not p.titulo.strip().startswith("·"), f"{url}: título vacío")
        self.assertEqual(p.h1, 1, f"{url}: debe haber exactamente un <h1> (hay {p.h1})")
        self.assertTrue(p.main and p.saltar, f"{url}: falta <main> o el enlace «Saltar al contenido»")
        dup = {i for i in p.ids if p.ids.count(i) > 1}
        self.assertFalse(dup, f"{url}: ids duplicados {dup}")
        self.assertEqual(p.th_sin_scope, 0, f"{url}: hay <th> sin scope")
        self.assertFalse(p.inline_js, f"{url}: JavaScript en línea {p.inline_js}")
        self.assertEqual(p.js_href, 0, f"{url}: enlaces javascript:")
        for tag, a, en_label in p.controles:
            if a.get("type") in ("hidden", "submit", "button") or tag == "input" and a.get("type") == "image":
                continue
            etiquetado = en_label or a.get("aria-label") or a.get("aria-labelledby") or (
                a.get("id") and a["id"] in p.labels_for)
            self.assertTrue(etiquetado, f"{url}: control sin etiqueta {tag} name={a.get('name')}")
        for a, texto in p.botones:
            self.assertTrue(texto.strip() or a.get("aria-label"), f"{url}: botón sin nombre accesible {a}")
        for a, texto in p.enlaces:
            self.assertTrue(texto.strip() or a.get("aria-label"), f"{url}: enlace sin texto {a.get('href')}")
        for form, boton in p.forms_peligrosos:
            # Las acciones destructivas en un POST directo piden confirmación; las que llevan a una
            # página de confirmación (enlaces) ya la tienen.
            if (form.get("method") or "").lower() == "post":
                self.assertTrue(form.get("data-confirm") is not None or boton.get("data-confirm")
                                or "data-pagina-confirmacion" in form,
                                f"{url}: acción destructiva sin confirmación {boton}")

    # ------------------------------------------------------------------
    def test_todas_las_pantallas_cumplen_la_norma(self):
        titulos = {}
        for u in self._usuarios():
            self.client.force_login(u)
            for url in self._urls(u.username):
                with self.subTest(usuario=u.username, url=url):
                    p = self._analizar(url)
                    self._comprobar(p, url)
                    titulos.setdefault(p.titulo.strip(), set()).add(url.split("?")[0])
        # 2.4.2: los títulos distinguen las páginas (como mucho, páginas del mismo tipo comparten título).
        genericos = [t for t, us in titulos.items() if len({re.sub(r"\d+", "N", x) for x in us}) > 1]
        self.assertFalse(genericos, f"Títulos repetidos en páginas distintas: {genericos}")

    def test_acceso_y_ayuda_sin_sesion(self):
        for url in (reverse("login"), reverse("ayuda")):
            with self.subTest(url=url):
                self._comprobar(self._analizar(url), url)

    def test_login_con_autocompletado_y_error_claro(self):
        r = self.client.get(reverse("login"))
        self.assertContains(r, 'autocomplete="username"')
        self.assertContains(r, 'autocomplete="current-password"')
        r = self.client.post(reverse("login"), {"username": "admin", "password": "mala"})
        self.assertContains(r, 'role="alert"')
        self.assertContains(r, "no son correctos")

    def test_menu_indica_la_seccion_actual(self):
        self.client.force_login(User.objects.get(username="admin"))
        r = self.client.get(reverse("clientes"))
        self.assertContains(r, 'aria-current="page" href="%s"' % reverse("clientes"))

    def test_error_de_formulario_resumido_y_asociado_al_campo(self):
        self.client.force_login(User.objects.get(username="admin"))
        r = self.client.post(reverse("cliente_nuevo"), {"nombre": ""})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "No se ha guardado")
        self.assertContains(r, 'aria-invalid="true"')
        self.assertContains(r, 'id="id_nombre_error"')
        self.assertContains(r, 'aria-describedby="id_nombre_error"')

    def test_mensajes_de_resultado_anunciados(self):
        cli = m.Cliente.objects.filter(usuario__isnull=False, nivel__isnull=False).first()
        self.client.force_login(cli.usuario)
        r = cli.reservas.filter(estado="confirmada").order_by("-sesion__inicio").first()
        resp = self.client.post(reverse("reserva_cancelar", args=[r.pk]), follow=True)
        self.assertContains(resp, 'role="status"')
        self.assertContains(resp, "Hecho:")

    def test_paginas_de_error_amables(self):
        self.client.force_login(User.objects.get(username="admin"))
        with self.settings(DEBUG=False):
            r = self.client.get("/no-existe/")
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, "No encontramos esta página", status_code=404)
        cli = m.Cliente.objects.filter(usuario__isnull=False).first()
        self.client.force_login(cli.usuario)
        r = self.client.get(reverse("cuotas"))
        self.assertContains(r, "No tienes permiso", status_code=403)
