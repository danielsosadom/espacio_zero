"""T-02.2 / T-07.1 · Accesos denegados por rol y por objeto, y recorrido de las pantallas."""

from io import StringIO

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from gestion import models as m

from .base import Escenario

SOLO_STAFF = ["sesiones_gestion", "generar_sesiones", "ocupacion", "grupos", "festivos", "cuotas", "precios",
              "politicas", "auditoria", "matriz_permisos", "creditos_pendientes", "cliente_nuevo"]


class AccesoPorRol(Escenario):
    def setUp(self):
        self.cli = self.cliente("Propio", con_usuario=True)
        self.otro = self.cliente("Ajeno", con_usuario=True)
        self.s = self.sesion(self.en(dias=2))
        self.r_otro = self.reservar(self.otro, self.s)

    def test_anonimo_redirige_a_login(self):
        r = self.client.get(reverse("agenda"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("login"), r["Location"])

    def test_cliente_denegado_en_pantallas_de_gestion(self):
        self.client.force_login(self.cli.usuario)
        for nombre in SOLO_STAFF + ["clientes", "incidencias"]:
            with self.subTest(nombre):
                self.assertEqual(self.client.get(reverse(nombre)).status_code, 403)

    def test_docente_denegado_en_pantallas_administrativas(self):
        self.client.force_login(self.u_doc1)
        for nombre in SOLO_STAFF:
            with self.subTest(nombre):
                self.assertEqual(self.client.get(reverse(nombre)).status_code, 403)

    def test_cliente_no_gestiona_reservas_ajenas(self):
        self.client.force_login(self.cli.usuario)
        for url in (reverse("reserva_cancelar", args=[self.r_otro.pk]), reverse("reserva_trasladar", args=[self.r_otro.pk])):
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url, {"destino": self.s.pk}).status_code, 403)
        self.r_otro.refresh_from_db()
        self.assertEqual(self.r_otro.estado, m.Reserva.Estado.CONFIRMADA)

    def test_cliente_no_ve_detalle_de_sesion(self):
        self.client.force_login(self.cli.usuario)
        self.assertEqual(self.client.get(reverse("sesion_detalle", args=[self.s.pk])).status_code, 403)

    def test_docente_solo_sus_sesiones_publicadas(self):
        ajena = self.sesion(self.en(dias=3), docente=self.doc2)
        borrador = self.sesion(self.en(dias=4), estado="borrador")
        self.client.force_login(self.u_doc1)
        self.assertEqual(self.client.get(reverse("sesion_detalle", args=[self.s.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("sesion_detalle", args=[ajena.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("sesion_detalle", args=[borrador.pk])).status_code, 403)

    def test_docente_no_resuelve_incidencias(self):
        inc = m.IncidenciaDocente.objects.create(docente=self.doc1, inicio=self.en(), fin=self.en(horas=1), motivo_operativo="x")
        self.client.force_login(self.u_doc1)
        self.assertEqual(self.client.get(reverse("incidencia_detalle", args=[inc.pk])).status_code, 403)

    def test_administracion_no_edita_politicas(self):
        self.client.force_login(self.u_adm)
        self.assertEqual(self.client.get(reverse("politicas")).status_code, 200)
        r = self.client.post(reverse("politicas"), {"caducidad_recuperacion_dias": 1})
        self.assertEqual(r.status_code, 403)
        self.assertIsNone(m.Politica.actual().caducidad_recuperacion_dias)

    def test_cliente_cancela_su_reserva_via_web(self):
        r = self.reservar(self.cli, self.sesion(self.en(dias=3)))
        self.client.force_login(self.cli.usuario)
        resp = self.client.post(reverse("reserva_cancelar", args=[r.pk]))
        self.assertEqual(resp.status_code, 302)
        r.refresh_from_db()
        self.assertEqual(r.estado, m.Reserva.Estado.CANCELADA)
        self.assertTrue(m.Recuperacion.objects.filter(cliente=self.cli).exists())

    def test_actualizar_claves_solo_cambia_el_acceso_inicial_de_cuentas_demo(self):
        anterior = self._user("admin", m.Rol.ADMINISTRACION)
        anterior.set_password("zero2026")
        anterior.save(update_fields=["password"])
        reciente = self._user("docente2", m.Rol.DOCENTE)
        reciente.set_password("pilates")
        reciente.save(update_fields=["password"])
        personal = self._user("docente1", m.Rol.DOCENTE)
        ajena = self._user("otra_cuenta", m.Rol.CLIENTE)
        ajena.set_password("zero2026")
        ajena.save(update_fields=["password"])

        call_command("cargar_demo", actualizar_claves=True, stdout=StringIO())

        anterior.refresh_from_db()
        reciente.refresh_from_db()
        personal.refresh_from_db()
        ajena.refresh_from_db()
        self.assertTrue(anterior.check_password("zero"))
        self.assertTrue(reciente.check_password("zero"))
        self.assertTrue(personal.check_password("x"))
        self.assertTrue(ajena.check_password("zero2026"))
        self.assertTrue(m.Reserva.objects.filter(pk=self.r_otro.pk, estado=m.Reserva.Estado.CONFIRMADA).exists())


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class RecorridoPantallas(TestCase):
    """Prueba de humo: todas las pantallas responden con los datos de demostración."""

    @classmethod
    def setUpTestData(cls):
        call_command("cargar_demo", stdout=StringIO())

    def test_acceso_de_demo_local_con_la_clave_del_readme(self):
        self.assertContains(self.client.get(reverse("login")), "<code>zero</code>", html=True)
        for nombre in ("admin", "direccion", "docente1", "cliente1"):
            with self.subTest(nombre):
                self.assertTrue(self.client.login(username=nombre, password="zero"))

    def test_pantallas_staff(self):
        from django.contrib.auth.models import User

        for usuario in ("direccion", "admin"):
            self.client.force_login(User.objects.get(username=usuario))
            urls = [reverse(n) for n in ["inicio", "agenda", "clientes", "incidencias", "incidencia_nueva",
                                         "notificaciones"] + SOLO_STAFF]
            urls += [reverse("sesion_detalle", args=[s.pk]) for s in m.Sesion.objects.all()[:3]]
            urls += [reverse("cliente_detalle", args=[m.Cliente.objects.first().pk]),
                     reverse("cliente_valorar", args=[m.Cliente.objects.first().pk]),
                     reverse("grupo_detalle", args=[m.Grupo.objects.first().pk]),
                     reverse("incidencia_detalle", args=[m.IncidenciaDocente.objects.first().pk])]
            for u in urls:
                with self.subTest(usuario=usuario, url=u):
                    self.assertEqual(self.client.get(u).status_code, 200)

    def test_flujo_lote_y_csv(self):
        from django.contrib.auth.models import User

        self.client.force_login(User.objects.get(username="admin"))
        r = self.client.post(reverse("cuotas"), {"accion": "borradores"})
        lote = m.LoteFacturacion.objects.get()
        self.assertRedirects(r, reverse("lote_detalle", args=[lote.pk]))
        csv = self.client.get(reverse("lote_csv", args=[lote.pk]))
        self.assertEqual(csv.status_code, 200)
        self.assertIn("BORRADOR SIN VALIDEZ FISCAL", csv.content.decode("utf-8"))
        b = lote.borradores.first()
        self.assertContains(self.client.get(reverse("borrador_ver", args=[b.pk])), "sin validez fiscal")

    def test_pantallas_docente_y_cliente(self):
        from django.contrib.auth.models import User

        self.client.force_login(User.objects.get(username="docente1"))
        for n in ("inicio", "agenda", "clientes", "incidencias", "incidencia_nueva", "notificaciones"):
            self.assertEqual(self.client.get(reverse(n)).status_code, 200, n)
        cli = m.Cliente.objects.filter(usuario__isnull=False, nivel__isnull=False).first()
        self.client.force_login(cli.usuario)
        self.assertEqual(self.client.get(reverse("inicio")).status_code, 302)
        for n in ("mis_reservas", "agenda", "notificaciones"):
            self.assertEqual(self.client.get(reverse(n)).status_code, 200, n)
        r = cli.reservas.filter(estado="confirmada", sesion__inicio__gt=m.Sesion.objects.first().inicio).last()
        if r:
            self.assertEqual(self.client.get(reverse("reserva_trasladar", args=[r.pk])).status_code, 200)
            self.assertEqual(self.client.get(reverse("reserva_cancelar", args=[r.pk])).status_code, 200)
