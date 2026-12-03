# Integración local de Blender 4.4 + ZLUDA (GPU AMD)

## ¿Qué es ZLUDA y por qué existe esta carpeta?

**ZLUDA** es una capa de compatibilidad que traduce llamadas **CUDA** (originalmente exclusivas de NVIDIA) para ejecutarlas sobre tarjetas gráficas **AMD** (por ejemplo, una Radeon RX 580).

En computadoras con tarjetas AMD que no cuentan con soporte oficial reciente de HIP/ROCm en Blender, Blender suele ignorar la tarjeta de video y renderizar únicamente con la **CPU** (mucho más lento). Al ejecutar Blender a través de `zluda.exe`, Blender detecta la GPU AMD como dispositivo `CUDA` y permite aprovecharla al 100 % para renderizado.

El acceso directo original del escritorio (`Blender_admin.bat`) incluye comandos `pause` y no reenvía argumentos (`%*`), por lo que no puede usarse en automatizaciones en segundo plano (`--background --python ...`).

## Qué contiene esta carpeta

- `blender_zluda_headless.bat`: *Wrapper* sin pausas que valida la existencia de `zluda.exe` y `blender.exe` y reenvía todos los argumentos (`%*`) directamente a Blender bajo ZLUDA usando el separador `--` (para que `zluda.exe` no interprete flags como `--version` o `--background` como propios).

## Requisitos para otros usuarios (descarga y rutas)

Si estás usando este *fork* en otro equipo con GPU AMD:

1. **Descargar ZLUDA:** Obtén los binarios de ZLUDA desde su repositorio oficial en GitHub: `https://github.com/vosen/ZLUDA/releases`.
2. **Instalar Blender 4.4** (o ajustar la ruta a tu versión instalada).
3. **Configurar las rutas:**
   - **Instalación desde el repositorio (editable / código fuente):** edita `ZLUDA_EXE` y `BLENDER_EXE` en `blender/zluda-local/blender_zluda_headless.bat` según dónde descomprimiste ZLUDA e instalaste Blender (por defecto `C:\Users\USUARIO\Downloads\zluda\zluda.exe` y `C:\Program Files\Blender Foundation\Blender 4.4\blender.exe`), o define esas mismas variables de entorno.
   - **Instalación vía wheel / PyPI (`pip install cli-anything-blender`):** el paquete instalado incluye su propia copia empaquetada (`cli_anything/blender/utils/blender_zluda_headless.bat`) y no lee la carpeta del repositorio; define las variables de entorno `ZLUDA_EXE` y `BLENDER_EXE` (o `CLI_ANYTHING_BLENDER_ZLUDA_WRAPPER=<ruta_al_bat>`) para que tu configuración aplique sin editar archivos dentro de `site-packages`.

## Cómo se integra con `cli-anything-blender`

1. **`utils/blender_backend.py`**: detecta automáticamente `zluda.exe` y `blender.exe` en Windows leyendo la configuración de `CLI_ANYTHING_BLENDER_ZLUDA_WRAPPER`, `blender/zluda-local/blender_zluda_headless.bat` o el recurso empaquetado (respetando las variables de entorno `ZLUDA_EXE` y `BLENDER_EXE`), e invoca `zluda.exe -- blender.exe ...` directamente sin intermediario `cmd.exe` (salvo que se defina `BLENDER_EXECUTABLE` o `CLI_ANYTHING_BLENDER_USE_ZLUDA=0`).
2. **`utils/bpy_gen.py`**: Al generar scripts para `CYCLES`, configura `scene.cycles.device = 'GPU'` e intenta habilitar el dispositivo `CUDA` en las preferencias de Cycles (con respaldo a `CPU` si falla la inicialización).

## Notas importantes de ejecución (permisos y motores)

- **Cycles con ZLUDA:** En pruebas locales con Blender 4.4 + ZLUDA (RX 580), **Cycles** requiere que la terminal o el proceso se ejecute **como Administrador** para inicializar el contexto CUDA (`cuCtxPushCurrent`); en una terminal estándar sin elevación puede fallar con `Failed to configure CUDA context (Invalid context)`.
- **EEVEE (`BLENDER_EEVEE_NEXT`):** Funciona normalmente en modo *headless* bajo `blender_zluda_headless.bat` sin necesidad de permisos de administrador.
- **Modo sin ZLUDA (CPU):** Si necesitas correr Cycles en CPU desde una terminal sin permisos de administrador, ejecuta con `CLI_ANYTHING_BLENDER_USE_ZLUDA=0`.

## Controles por variables de entorno

- `ZLUDA_EXE=<ruta>`: ruta a `zluda.exe` (recomendado en instalaciones *wheel* / `pip install cli-anything-blender`; sobreescribe el valor del `.bat`).
- `BLENDER_EXE=<ruta>`: ruta a `blender.exe` usada junto con ZLUDA (recomendado en instalaciones *wheel*; sobreescribe el valor del `.bat`).
- `CLI_ANYTHING_BLENDER_ZLUDA_WRAPPER=<ruta>`: ruta a un archivo `.bat` externo personalizado desde el cual leer `ZLUDA_EXE` y `BLENDER_EXE`.
- `CLI_ANYTHING_BLENDER_USE_ZLUDA=0`: desactiva el uso automático de ZLUDA y usa `blender.exe` estándar.
- `CLI_ANYTHING_BLENDER_CYCLES_DEVICE=CPU`: fuerza Cycles en CPU en el script generado.
- `BLENDER_EXECUTABLE=<ruta>`: fuerza un ejecutable específico de Blender.
