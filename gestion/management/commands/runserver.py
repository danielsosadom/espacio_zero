from django.contrib.staticfiles.management.commands.runserver import Command as StaticRunserver
from django.core.management.base import CommandError


class Command(StaticRunserver):
    help = "Inicia la demostración de P3 en una dirección local."

    def inner_run(self, *args, **options):
        if self.addr not in {"127.0.0.1", "localhost", "::1"}:
            raise CommandError("La demo solo se puede ejecutar en localhost (127.0.0.1 o ::1).")
        return super().inner_run(*args, **options)
