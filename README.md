# Zero Espacio Pilates · P3

## 1. Preparar la carpeta

Necesitas Python 3.12 o posterior instalado. Descomprime `Zero_Espacio_Pilates_P3.zip` y abre la carpeta `espacio_zero_p3`. Dentro están `manage.py`, `requirements.txt` y `wheels`.

En Windows, abre esa carpeta en el Explorador de archivos, escribe `powershell` en la barra de direcciones y pulsa Intro. En macOS o Linux, abre una terminal en la carpeta `espacio_zero_p3`.

## 2. Instalar y arrancar

Ejecuta los comandos de tu sistema en orden. Las dependencias se instalan desde `wheels`, la carpeta incluida en el ZIP.

**Windows con PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --find-links wheels -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py cargar_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Si en Windows usas el comando `py` para abrir Python, ejecuta `py -m venv .venv` como primer paso.

**macOS o Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --no-index --find-links wheels -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py cargar_demo
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

## 3. Entrar en Zero

Deja la terminal abierta y entra desde el navegador cuando aparezca `Starting development server`. [Abrir Zero en el navegador](http://127.0.0.1:8000/acceso/)

La contraseña de todos los usuarios de la entrega es **`zero`**, en minúsculas.

| Perfil | Usuario |
| --- | --- |
| Administración | `admin` |
| Dirección | `direccion` |
| Docencia | `docente1` a `docente4` |
| Cliente | `cliente1` a `cliente24` |

Pulsa **Ctrl+C** en la terminal para cerrar Zero. Para volver a abrirlo, ejecuta el último comando de arranque de tu sistema desde la misma carpeta.
