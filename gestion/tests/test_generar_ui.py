"""Generación de borradores desde la interfaz: mes completo y selección de todos los grupos."""
import io
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from gestion import models as m
from gestion import services as sv
from gestion.forms import GenerarSesionesForm


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class GenerarDesdeUI(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("cargar_demo", stdout=io.StringIO())

    def setUp(self):
        self.client.force_login(User.objects.get(username="admin"))
        self.grupos = list(m.Grupo.objects.filter(activo=True))
        # Un mes sin sesiones generadas: tres meses vista.
        self.mes = sv.mes_siguiente(sv.mes_siguiente(sv.mes_siguiente(timezone.localdate())))

    def _dias_del_mes(self, dia_semana):
        fin = sv.mes_siguiente(self.mes)
        return sum(1 for i in range((fin - self.mes).days) if date.fromordinal(self.mes.toordinal() + i).weekday() == dia_semana)

    def test_por_defecto_mes_siguiente_y_todos_los_grupos(self):
        f = GenerarSesionesForm()
        self.assertEqual(f.initial["mes"], f"{sv.mes_siguiente(timezone.localdate()):%Y-%m}")
        self.assertEqual(set(f.initial["grupos"]), {g.pk for g in self.grupos})
        r = self.client.get(reverse("generar_sesiones"))
        self.assertEqual(r.status_code, 200)
        for g in self.grupos:
            self.assertContains(r, f'id="grupo-{g.pk}"')
        self.assertContains(r, "Seleccionar todos")
        self.assertEqual(r.content.decode().count('name="grupos"'), len(self.grupos))
        self.assertEqual(r.content.decode().count("checked"), len(self.grupos) + 1)  # + radio «mes»

    def test_mes_completo_para_todos_los_grupos(self):
        r = self.client.post(reverse("generar_sesiones"), {
            "periodo": "mes", "mes": f"{self.mes:%Y-%m}", "grupos": [g.pk for g in self.grupos]})
        fin = sv.mes_siguiente(self.mes)
        ultimo = fin - timedelta(days=1)
        self.assertRedirects(r, f"{reverse('sesiones_gestion')}?estado=borrador"
                                f"&desde={self.mes:%Y-%m-%d}&hasta={ultimo:%Y-%m-%d}")
        for g in self.grupos:
            n = m.Sesion.objects.filter(grupo=g, inicio__date__gte=self.mes, inicio__date__lt=fin).count()
            self.assertEqual(n, self._dias_del_mes(g.dia_semana), g.nombre)
        self.assertFalse(m.Sesion.objects.filter(inicio__date__gte=self.mes, inicio__date__lt=fin)
                         .exclude(estado="borrador").exists())

    def test_repetir_el_mes_no_duplica_y_lo_resume(self):
        datos = {"periodo": "mes", "mes": f"{self.mes:%Y-%m}", "grupos": [g.pk for g in self.grupos]}
        self.client.post(reverse("generar_sesiones"), datos)
        antes = m.Sesion.objects.count()
        r = self.client.post(reverse("generar_sesiones"), datos, follow=True)
        self.assertEqual(m.Sesion.objects.count(), antes)
        self.assertContains(r, "No se ha creado ninguna sesión nueva")
        self.assertContains(r, "ya existían y no se han duplicado")

    def test_solo_los_grupos_marcados(self):
        g = self.grupos[0]
        self.client.post(reverse("generar_sesiones"), {"periodo": "mes", "mes": f"{self.mes:%Y-%m}", "grupos": [g.pk]})
        fin = sv.mes_siguiente(self.mes)
        en_mes = m.Sesion.objects.filter(inicio__date__gte=self.mes, inicio__date__lt=fin)
        self.assertEqual(set(en_mes.values_list("grupo", flat=True)), {g.pk})

    def test_sin_grupos_o_sin_mes_muestra_error_claro(self):
        r = self.client.post(reverse("generar_sesiones"), {"periodo": "mes", "mes": f"{self.mes:%Y-%m}"})
        self.assertContains(r, "Elige al menos un grupo.")
        r = self.client.post(reverse("generar_sesiones"), {"periodo": "mes", "mes": "", "grupos": [self.grupos[0].pk]})
        self.assertContains(r, "Elige el mes que quieres preparar.")

    def test_fechas_concretas(self):
        g = self.grupos[0]
        r = self.client.post(reverse("generar_sesiones"), {
            "periodo": "fechas", "desde": "2027-06-10", "hasta": "2027-06-01", "grupos": [g.pk]})
        self.assertContains(r, "igual o posterior al primero")
        self.client.post(reverse("generar_sesiones"), {
            "periodo": "fechas", "desde": "2027-06-01", "hasta": "2027-06-14", "grupos": [g.pk]})
        self.assertEqual(m.Sesion.objects.filter(grupo=g, inicio__date__range=(date(2027, 6, 1), date(2027, 6, 14))).count(), 2)
