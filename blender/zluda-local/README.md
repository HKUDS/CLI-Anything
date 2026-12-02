# Integración local de Blender 4.4 + ZLUDA (GPU AMD)

## ¿Por qué existe esta carpeta?

En este equipo se utiliza una tarjeta gráfica AMD (RX 580). De forma nativa, Blender en Windows no aprovecha CUDA en esa GPU y tiende a renderizar usando solo la CPU. Para habilitar el uso de la tarjeta de video al 100%, Blender se ejecuta a través de **ZLUDA** (`zluda.exe`), que traduce las llamadas CUDA hacia la GPU AMD.

El acceso directo original del escritorio (`Blender_admin.bat`) incluye comandos `pause` y no reenvía argumentos de línea de comandos (`%*`), por lo que no puede ser usado en automatizaciones en segundo plano (`--background --python ...`).

## Qué contiene esta carpeta

- `blender_zluda_headless.bat`: *Wrapper* sin pausas que valida la existencia de `zluda.exe` y `blender.exe` y reenvía todos los argumentos (`%*`) directamente a Blender bajo ZLUDA usando el separador `--` (para que `zluda.exe` no interprete flags como `--version` o `--background` como propios).

## Rutas locales configuradas

- **ZLUDA:** `C:\Users\USUARIO\Downloads\zluda\zluda.exe`
- **Blender:** `C:\Program Files\Blender Foundation\Blender 4.4\blender.exe`

## Cómo se integra con `cli-anything-blender`

1. **`utils/blender_backend.py`**: `find_blender()` detecta automáticamente `blender_zluda_headless.bat` en Windows cuando `zluda.exe` y `blender.exe` existen en las rutas configuradas (a menos que se defina `BLENDER_EXECUTABLE` o `CLI_ANYTHING_BLENDER_USE_ZLUDA=0`).
2. **`utils/bpy_gen.py`**: Al generar scripts para el motor `CYCLES`, configura `scene.cycles.device = 'GPU'` e intenta habilitar el dispositivo `CUDA` en las preferencias de Cycles (con respaldo seguro si no hay dispositivo disponible), para que los renders *headless* utilicen la GPU vía ZLUDA en lugar de caer en la CPU.

## Controles por variables de entorno

- `CLI_ANYTHING_BLENDER_USE_ZLUDA=0`: desactiva el uso automático de ZLUDA y vuelve a buscar `blender` estándar.
- `CLI_ANYTHING_BLENDER_CYCLES_DEVICE=CPU`: fuerza Cycles en CPU si fuera necesario.
- `BLENDER_EXECUTABLE=<ruta>`: fuerza un ejecutable específico de Blender.
