"""
Carga un conjunto de datos FICTICIOS (T-02.3): no usa información real ni de TIMP.

    python manage.py cargar_demo                       # crea datos si la BD está vacía
    python manage.py cargar_demo --actualizar-claves     # actualiza las contraseñas de la demo
    python manage.py cargar_demo --reset                # borra los datos de gestión y recrea
"""

import random
from datetime import time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from gestion import models as m
from gestion import services as sv

CLAVE = "zero"
CLAVES_ANTERIORES = ("pilates", "zero2026")
ROLES_DEMO = {
    "direccion": m.Rol.DIRECCION,
    "admin": m.Rol.ADMINISTRACION,
    **{f"docente{numero}": m.Rol.DOCENTE for numero in range(1, 5)},
    **{f"cliente{numero}": m.Rol.CLIENTE for numero in range(1, 25)},
}

NOMBRES = ["Lucía", "Carmen", "Ana", "Marta", "Elena", "Laura", "Sara", "Paula", "Nerea", "Irene", "Alba", "Noelia",
           "Javier", "Carlos", "David", "Pablo", "Sergio", "Raúl", "Iván", "Rubén", "Cristina", "Raquel", "Beatriz", "Yaiza"]
APELLIDOS = ["Santana", "Suárez", "Rodríguez", "Hernández", "Pérez", "Medina", "Ojeda", "Quintana", "Déniz", "Cabrera",
             "Betancor", "Sosa", "Falcón", "Henríquez", "Ramírez", "Vega"]


def usuario(username, rol, first="", last=""):
    u, _ = User.objects.get_or_create(username=username, defaults={"first_name": first, "last_name": last})
    u.set_password(CLAVE)
    u.save()
    m.Perfil.objects.update_or_create(usuario=u, defaults={"rol": rol})
    return u


class Command(BaseCommand):
    help = "Carga datos ficticios de demostración"

    def add_arguments(self, parser):
        opciones = parser.add_mutually_exclusive_group()
        opciones.add_argument("--reset", action="store_true", help="Borra los datos de gestión existentes antes de cargar")
        opciones.add_argument("--actualizar-claves", action="store_true", help="Actualiza las contraseñas iniciales de la demo")

    @transaction.atomic
    def handle(self, *args, reset=False, actualizar_claves=False, **kw):
        from django.conf import settings

        if actualizar_claves:
            self._actualizar_claves()
            return

        # Los avisos de la carga inicial se registran en BD pero no se imprimen en consola.
        settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
        if m.Sesion.objects.exists() and not reset:
            self.stdout.write(self.style.WARNING("Ya hay datos. Usa --reset para recrearlos."))
            return
        if reset:
            for modelo in (m.FacturaBorrador, m.LoteFacturacion, m.Cuota, m.Notificacion, m.SesionAfectada,
                           m.IncidenciaDocente, m.Recuperacion, m.Reserva, m.Sesion, m.Grupo, m.Cliente, m.Docente,
                           m.Festivo, m.SolicitudCambioPrecio, m.Modalidad, m.Nivel, m.RegistroCambio, m.Politica):
                modelo.objects.all().delete()
            User.objects.filter(perfil__isnull=False).delete()

        rnd = random.Random(2026)
        m.Politica.actual()

        # Usuarios de dirección y administración
        dir_u = usuario("direccion", m.Rol.DIRECCION, "Titular", "Zero")
        adm_u = usuario("admin", m.Rol.ADMINISTRACION, "Administración", "Zero")

        # Catálogos
        ini = m.Nivel.objects.create(nombre="Inicial", orden=1)
        inter = m.Nivel.objects.create(nombre="Intermedio", orden=2)
        avz = m.Nivel.objects.create(nombre="Avanzado", orden=3)
        niveles = [ini, inter, avz]
        g1 = m.Modalidad.objects.create(nombre="Grupal 1 clase/semana", tipo="grupal", clases_semanales=1,
                                        precio_mensual=Decimal("55.00"), capacidad_por_defecto=8)
        g2 = m.Modalidad.objects.create(nombre="Grupal 2 clases/semana", tipo="grupal", clases_semanales=2,
                                        precio_mensual=Decimal("90.00"), capacidad_por_defecto=8)
        sp = m.Modalidad.objects.create(nombre="Semiprivada 1 clase/semana", tipo="semiprivada", clases_semanales=1,
                                        precio_mensual=Decimal("95.00"), capacidad_por_defecto=3)

        # Docentes (turnos como en la P1: mañana, tarde, mañana y tarde, fisio 3 mañanas + 1 tarde)
        datos_doc = [
            ("docente1", "Andrea Morales", False, False, niveles),
            ("docente2", "Jonay Castro", False, True, niveles),          # osteópata
            ("docente3", "Marina León", False, False, [ini, inter]),
            ("docente4", "Héctor Alemán", True, False, niveles),          # fisioterapeuta
        ]
        docentes = []
        for user, nombre, fisio, osteo, nivs in datos_doc:
            u = usuario(user, m.Rol.DOCENTE, *nombre.split(" ", 1))
            d = m.Docente.objects.create(usuario=u, nombre=nombre, email=f"{user}@zero-pilates.test",
                                         es_fisioterapeuta=fisio, es_osteopata=osteo)
            d.niveles.set(nivs)
            docentes.append(d)
        d1, d2, d3, d4 = docentes

        # Grupos semanales (L=0 … V=4)
        def grupo(nombre, nivel, doc, dia, h, cap=8, minimo=3, tipo="grupal"):
            return m.Grupo.objects.create(nombre=nombre, nivel=nivel, docente=doc, dia_semana=dia,
                                          hora_inicio=time(*h), capacidad=cap, ocupacion_minima=minimo,
                                          modalidad_tipo=tipo)
        grupos = {
            ini: [grupo("Inicial L-M mañana", ini, d1, 0, (9, 30)), grupo("Inicial X tarde", ini, d3, 2, (18, 0)),
                  grupo("Inicial V mañana", ini, d4, 4, (10, 0))],
            inter: [grupo("Intermedio M tarde", inter, d3, 1, (19, 0)), grupo("Intermedio J mañana", inter, d1, 3, (9, 30)),
                    grupo("Intermedio V tarde", inter, d2, 4, (18, 30))],
            avz: [grupo("Avanzado L tarde", avz, d2, 0, (19, 0)), grupo("Avanzado J tarde", avz, d2, 3, (19, 0))],
        }
        grupo("Semiprivada X mañana", inter, d4, 2, (11, 0), cap=3, minimo=2, tipo="semiprivada")

        # Clientes ficticios
        hoy = timezone.localdate()
        clientes = []
        for i in range(24):
            n = NOMBRES[i]
            ap = f"{rnd.choice(APELLIDOS)} {rnd.choice(APELLIDOS)}"
            u = usuario(f"cliente{i + 1}", m.Rol.CLIENTE, n, ap)
            mod = g2 if i % 3 == 0 else g1
            sin_valorar = i in (21, 22, 23)
            c = m.Cliente.objects.create(
                usuario=u, nombre=n, apellidos=ap, email=f"cliente{i + 1}@ejemplo.test",
                telefono=f"6{rnd.randint(10000000, 99999999)}", modalidad=mod,
                nivel=None if sin_valorar else niveles[i % 3],
                fecha_valoracion=None if sin_valorar else hoy - timedelta(days=rnd.randint(30, 400)),
                valorado_por=None if sin_valorar else rnd.choice(docentes),
            )
            clientes.append(c)

        # Asignación a grupos respetando nivel y número de clases semanales
        for c in clientes:
            if not c.valorado:
                continue
            opciones = [g for g in grupos[c.nivel] if g.miembros.count() < g.capacidad]
            rnd.shuffle(opciones)
            for g in opciones[: c.modalidad.clases_semanales]:
                sv.asignar_a_grupo(c, g, adm_u)

        # Agenda: 4 semanas desde el lunes actual; 3 publicadas y la última en borrador
        lunes = hoy - timedelta(days=hoy.weekday())
        fin = lunes + timedelta(days=27)
        for g in m.Grupo.objects.all():
            sv.generar_sesiones(g, lunes, fin, adm_u)
        corte = sv.local_aware(lunes + timedelta(days=21), time.min)
        sv.publicar_sesiones(m.Sesion.objects.filter(inicio__lt=corte), adm_u)

        # Marcar asistencia de las sesiones ya pasadas de esta semana
        for r in m.Reserva.objects.filter(sesion__fin__lt=timezone.now(), estado="confirmada"):
            r.estado = "asistida" if rnd.random() > 0.15 else "no_asistida"
            r.save(update_fields=["estado"])

        # Festivos (nacionales). Se aplica el primero; el segundo queda pendiente para la demo.
        for fecha, desc in [(hoy.replace(month=12, day=8), "Inmaculada Concepción"), (hoy.replace(month=12, day=25), "Navidad")]:
            if lunes <= fecha <= fin:
                f = m.Festivo.objects.create(fecha=fecha, descripcion=desc)
                if desc == "Inmaculada Concepción" and fecha > hoy:
                    sv.aplicar_festivo(f, adm_u)

        # Cancelaciones de clientes: una con antelación suficiente y otra tardía
        futuras = list(m.Reserva.objects.filter(estado="confirmada", sesion__estado="publicada",
                                                sesion__inicio__gt=timezone.now() + timedelta(hours=30))[:2])
        if futuras:
            sv.cancelar_reserva(futuras[0], futuras[0].cliente.usuario)
        tardia = m.Reserva.objects.filter(
            estado="confirmada", sesion__estado="publicada",
            sesion__inicio__gt=timezone.now() + timedelta(hours=1),
            sesion__inicio__lt=timezone.now() + timedelta(hours=11),
        ).first()
        if tardia:
            sv.cancelar_reserva(tardia, tardia.cliente.usuario)

        # Ausencia docente: Jonay Castro, próximos 3 días (afecta a clases con <12 h y ≥12 h)
        ahora = timezone.now()
        sv.registrar_incidencia(d2, ahora, ahora + timedelta(days=3), "Asunto personal", adm_u)

        # Cuotas del mes y una solicitud de cambio de precio para dirección
        sv.generar_cuotas(hoy, adm_u)
        for q in m.Cuota.objects.all()[:6]:
            sv.marcar_pagada(q, adm_u)
        sv.solicitar_cambio_precio(g1, Decimal("58.00"), adm_u)

        self.stdout.write(self.style.SUCCESS(
            f"Datos de demostración cargados: {m.Cliente.objects.count()} clientes, "
            f"{m.Sesion.objects.count()} sesiones, {m.Reserva.objects.count()} reservas.\n"
            f"Usuarios: direccion, admin, docente1..4, cliente1..24 · contraseña: {CLAVE}"
        ))

    def _actualizar_claves(self):
        usuarios = User.objects.filter(
            username__in=ROLES_DEMO, is_active=True, is_staff=False, is_superuser=False,
        ).select_related("perfil")
        actualizadas = 0
        for usuario in usuarios:
            perfil = getattr(usuario, "perfil", None)
            if perfil is None or perfil.rol != ROLES_DEMO[usuario.username]:
                continue
            if not any(usuario.check_password(clave) for clave in CLAVES_ANTERIORES):
                continue
            usuario.set_password(CLAVE)
            usuario.save(update_fields=["password"])
            actualizadas += 1
        self.stdout.write(self.style.SUCCESS(f"Contraseñas de demostración actualizadas: {actualizadas}."))
