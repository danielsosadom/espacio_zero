from django.test import Client

from gestion.models import Reserva

from .base import Escenario


class SesionesPorPerfilTests(Escenario):
    def setUp(self):
        self.navegador = Client(enforce_csrf_checks=True)
        self.alumna = self.cliente(con_usuario=True)

    def entrar(self, usuario, destino, acceso="/acceso/", siguiente=""):
        formulario = self.navegador.get(acceso, {"next": siguiente})
        return self.enviar_acceso(formulario, usuario, destino)

    def enviar_acceso(self, formulario, usuario, destino):
        self.assertEqual(formulario.status_code, 200)
        accion = formulario.context.get("accion_acceso", formulario.wsgi_request.path)
        respuesta = self.navegador.post(accion, {
            "username": usuario.username,
            "password": "x",
            "next": formulario.context["next"],
            "csrfmiddlewaretoken": str(formulario.context["csrf_token"]),
        })
        self.assertRedirects(respuesta, destino, fetch_redirect_response=False)
        return respuesta

    def comprobar_perfil(self, ruta, usuario):
        respuesta = self.navegador.get(ruta)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.wsgi_request.user, usuario)
        return respuesta

    def test_tres_accesos_abiertos_antes_de_iniciar_sesion(self):
        administracion, cliente, profesor = [self.navegador.get("/acceso/") for _ in range(3)]

        self.enviar_acceso(administracion, self.u_adm, "/")
        self.enviar_acceso(cliente, self.alumna.usuario, "/cliente/")
        self.enviar_acceso(profesor, self.u_doc1, "/profesor/")

        self.comprobar_perfil("/", self.u_adm)
        self.comprobar_perfil("/cliente/mis-reservas/", self.alumna.usuario)
        self.comprobar_perfil("/profesor/", self.u_doc1)

    def test_pestana_permite_reintentar_despues_de_una_contrasena_incorrecta(self):
        formulario = self.navegador.get("/acceso/")
        accion = formulario.context["accion_acceso"]
        respuesta = self.navegador.post(accion, {
            "username": self.u_doc1.username,
            "password": "incorrecta",
            "csrfmiddlewaretoken": str(formulario.context["csrf_token"]),
        })

        self.assertContains(respuesta, "El usuario o la contraseña no son correctos")
        self.assertEqual(respuesta.context["accion_acceso"], accion)
        self.enviar_acceso(respuesta, self.u_doc1, "/profesor/")

    def test_tres_perfiles_conservan_sus_formularios_y_sus_avisos(self):
        entrada = self.entrar(self.alumna.usuario, "/cliente/")
        self.assertEqual(entrada.cookies["sessionid_cliente"]["path"], "/cliente/")
        self.assertTrue(entrada.cookies["sessionid_cliente"]["httponly"])
        self.assertNotIn("sessionid", entrada.cookies)
        portal = self.comprobar_perfil("/cliente/mis-reservas/", self.alumna.usuario)
        self.assertContains(portal, 'href="/acceso/" target="_blank" rel="noopener"')

        reserva = self.reservar(self.alumna, self.sesion(self.en(dias=3)))
        cancelar = f"/cliente/reservas/{reserva.pk}/cancelar/"
        formulario = self.comprobar_perfil(cancelar, self.alumna.usuario)

        self.entrar(self.u_adm, "/")
        entrada = self.entrar(self.u_doc1, "/profesor/")
        self.assertEqual(entrada.cookies["sessionid_profesor"]["path"], "/profesor/")
        self.assertNotIn("sessionid", entrada.cookies)
        self.comprobar_perfil("/agenda/", self.u_adm)
        self.comprobar_perfil("/profesor/", self.u_doc1)
        self.assertEqual(self.navegador.get("/profesor/sesiones/").status_code, 403)
        self.assertEqual(self.navegador.get("/cliente/sesiones/").status_code, 403)

        respuesta = self.navegador.post(cancelar, {
            "csrfmiddlewaretoken": str(formulario.context["csrf_token"]),
        })
        self.assertRedirects(respuesta, "/cliente/mis-reservas/", fetch_redirect_response=False)
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado, Reserva.Estado.CANCELADA)
        aviso = "Reserva cancelada. Tienes una recuperación disponible."
        self.assertNotContains(self.comprobar_perfil("/", self.u_adm), aviso)
        self.assertNotContains(self.comprobar_perfil("/profesor/", self.u_doc1), aviso)
        self.assertContains(self.comprobar_perfil("/cliente/mis-reservas/", self.alumna.usuario), aviso)

    def test_cerrar_una_sesion_conserva_las_otras_y_permite_volver_a_entrar(self):
        self.entrar(self.u_adm, "/")
        self.entrar(self.u_doc1, "/profesor/agenda/?semana=2026-12-07", siguiente="/agenda/?semana=2026-12-07")
        self.entrar(self.alumna.usuario, "/cliente/")
        docente = self.comprobar_perfil("/profesor/", self.u_doc1)

        salida = self.navegador.post("/profesor/salir/", {
            "csrfmiddlewaretoken": str(docente.context["csrf_token"]),
        })
        self.assertRedirects(salida, "/profesor/acceso/", fetch_redirect_response=False)
        self.assertEqual(salida.cookies["sessionid_profesor"]["max-age"], 0)
        self.assertEqual(salida.cookies["sessionid_profesor"]["path"], "/profesor/")
        self.assertNotIn("sessionid", salida.cookies)
        self.assertNotIn("sessionid_cliente", salida.cookies)
        peticion = self.navegador.get("/profesor/agenda/")
        self.assertRedirects(peticion, "/profesor/acceso/?next=/profesor/agenda/", fetch_redirect_response=False)
        self.comprobar_perfil("/", self.u_adm)
        self.comprobar_perfil("/cliente/mis-reservas/", self.alumna.usuario)

        self.entrar(self.u_doc1, "/profesor/agenda/", "/profesor/acceso/", "/profesor/agenda/")
        self.comprobar_perfil("/profesor/agenda/", self.u_doc1)
