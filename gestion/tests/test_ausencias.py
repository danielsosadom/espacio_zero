"""PD-05 · Ausencias docentes (observación del profesor)."""

from datetime import timedelta

from gestion import models as m
from gestion import services as sv

from .base import Escenario


class DeteccionImpacto(Escenario):
    def test_detecta_solo_sesiones_del_intervalo_y_docente(self):
        dentro1 = self.sesion(self.en(horas=3))
        dentro2 = self.sesion(self.en(horas=13))
        fuera = self.sesion(self.en(dias=3))
        otro_docente = self.sesion(self.en(horas=5), docente=self.doc2)
        cancelada = self.sesion(self.en(horas=6), estado="cancelada")
        inc = sv.registrar_incidencia(self.doc1, self.en(), self.en(dias=1), "Indisposición")
        afectadas = set(inc.afectadas.values_list("sesion_id", flat=True))
        self.assertEqual(afectadas, {dentro1.pk, dentro2.pk})
        self.assertNotIn(fuera.pk, afectadas)
        self.assertNotIn(otro_docente.pk, afectadas)
        self.assertNotIn(cancelada.pk, afectadas)

    def test_13h_normal_y_3h_urgente(self):
        tres = self.sesion(self.en(horas=3))
        trece = self.sesion(self.en(horas=13))
        inc = sv.registrar_incidencia(self.doc1, self.en(), self.en(dias=1), "x")
        self.assertTrue(inc.afectadas.get(sesion=tres).urgente)
        self.assertFalse(inc.afectadas.get(sesion=trece).urgente)

    def test_sin_sesiones_queda_resuelta(self):
        inc = sv.registrar_incidencia(self.doc1, self.en(dias=10), self.en(dias=11), "x")
        self.assertEqual(inc.estado, m.IncidenciaDocente.Estado.RESUELTA)

    def test_motivo_se_limita_a_texto_operativo_corto(self):
        inc = sv.registrar_incidencia(self.doc1, self.en(), self.en(horas=1), "a" * 300)
        self.assertLessEqual(len(inc.motivo_operativo), 80)


class Resoluciones(Escenario):
    def _incidencia(self, horas=3):
        s = self.sesion(self.en(horas=horas))
        c = self.cliente(con_usuario=True)
        r = self.reservar(c, s)
        inc = sv.registrar_incidencia(self.doc1, self.en(), self.en(dias=1), "x")
        return inc, inc.afectadas.get(sesion=s), s, c, r

    def test_cancelacion_urgente_no_penaliza_al_cliente(self):
        inc, a, s, c, r = self._incidencia(horas=3)
        sv.resolver_cancelacion(a)
        r.refresh_from_db()
        self.assertEqual(r.estado, m.Reserva.Estado.CANCELADA_CENTRO)
        self.assertNotEqual(r.estado, m.Reserva.Estado.CANCELADA)
        self.assertTrue(m.Notificacion.objects.filter(cliente=c, asunto="Clase cancelada por el centro").exists())
        # Política sin validar: no hay crédito automático, pero queda pendiente de decisión
        self.assertFalse(m.Recuperacion.objects.exists())
        self.assertIn(r, sv.reservas_pendientes_de_credito())
        inc.refresh_from_db()
        self.assertEqual(inc.estado, m.IncidenciaDocente.Estado.RESUELTA)

    def test_credito_automatico_si_la_politica_esta_validada(self):
        pol = m.Politica.actual()
        pol.compensar_cancelacion_centro = True
        pol.save()
        _, a, s, c, r = self._incidencia(horas=3)
        sv.resolver_cancelacion(a)
        rec = m.Recuperacion.objects.get(cliente=c)
        self.assertEqual(rec.motivo, m.Recuperacion.Motivo.CAUSA_CENTRO)
        self.assertNotIn(r, sv.reservas_pendientes_de_credito())

    def test_concesion_manual_unica(self):
        _, a, s, c, r = self._incidencia()
        sv.resolver_cancelacion(a)
        r.refresh_from_db()
        sv.conceder_credito_centro(r)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.conceder_credito_centro(r)

    def test_sustitucion_valida_y_aviso_de_cambio_de_profesor(self):
        _, a, s, c, _ = self._incidencia(horas=13)
        sv.resolver_sustitucion(a, self.doc2)
        s.refresh_from_db()
        a.refresh_from_db()
        self.assertEqual(s.docente, self.doc2)
        self.assertEqual(s.estado, m.Sesion.Estado.PUBLICADA)
        self.assertEqual(a.resolucion, m.SesionAfectada.Resolucion.SUSTITUCION)
        self.assertTrue(m.Notificacion.objects.filter(cliente=c, asunto="Cambio en tu clase").exists())
        self.assertTrue(m.RegistroCambio.objects.filter(accion="Sustitución docente").exists())

    def test_sustituto_solapado_bloqueado(self):
        _, a, s, *_ = self._incidencia()
        self.sesion(s.inicio + timedelta(minutes=20), docente=self.doc2)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.resolver_sustitucion(a, self.doc2)
        s.refresh_from_db()
        self.assertEqual(s.docente, self.doc1)

    def test_sustituto_debe_impartir_el_nivel(self):
        _, a, *_ = self._incidencia()
        with self.assertRaises(sv.ReglaNegocioError):
            sv.resolver_sustitucion(a, self.doc3)  # doc3 solo imparte Avanzado

    def test_no_se_resuelve_dos_veces(self):
        _, a, *_ = self._incidencia()
        sv.resolver_sustitucion(a, self.doc2)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.resolver_cancelacion(a)

    def test_reprogramacion_y_cancelacion_posterior_sin_penalizacion(self):
        _, a, s, c, r = self._incidencia(horas=3)
        nuevo = self.en(dias=2)
        sv.resolver_reprogramacion(a, nuevo)
        s.refresh_from_db()
        self.assertEqual(s.inicio, nuevo)
        # El cliente no puede asistir y cancela con < 12 h respecto al nuevo horario: no se le penaliza
        sv.cancelar_reserva(r, momento=nuevo - timedelta(hours=1))
        r.refresh_from_db()
        self.assertEqual(r.estado, m.Reserva.Estado.CANCELADA_CENTRO)

    def test_reprogramacion_con_conflicto_rechazada(self):
        _, a, s, *_ = self._incidencia()
        ocupado = self.sesion(self.en(dias=2), docente=self.doc1)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.resolver_reprogramacion(a, ocupado.inicio)

    def test_reprogramacion_dentro_de_la_ausencia_rechazada(self):
        _, a, *_ = self._incidencia()
        with self.assertRaises(sv.ReglaNegocioError):
            sv.resolver_reprogramacion(a, self.en(horas=8))  # el docente sigue ausente
