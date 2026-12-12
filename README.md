<div align="center">

# VideoTranscriber

**Convierte vídeos de YouTube, Instagram, TikTok y Twitter (X) en texto desde tu ordenador.**

[![Licencia MIT](https://img.shields.io/badge/licencia-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![React](https://img.shields.io/badge/React-TypeScript-149eca.svg)](https://react.dev/)
[![faster-whisper](https://img.shields.io/badge/ASR-faster--whisper-2f6f73.svg)](https://github.com/SYSTRAN/faster-whisper)
[![Local](https://img.shields.io/badge/procesamiento-100%25_local-2f6f73.svg)](#privacidad-y-archivos)

</div>

![Pantalla de inicio de VideoTranscriber: pegar un enlace o subir un archivo, perfil y calidad del audio, biblioteca](docs/img/inicio.png)

VideoTranscriber descarga únicamente el audio necesario y lo transcribe mediante
[faster-whisper](https://github.com/SYSTRAN/faster-whisper). El reconocimiento se
ejecuta localmente. No necesita claves de API ni una suscripción.

**Estado:** versión `0.1.0`, pensada para uso personal en un solo ordenador (ver
[docs/PRODUCTION_GUIDE.md](docs/PRODUCTION_GUIDE.md)). Funciona en Windows con un
iniciador de doble clic, y en macOS y Linux con `scripts/setup.sh`.

<p align="center">
  <img src="docs/img/transcripcion.png" alt="Transcripción con dos hablantes, reproductor de audio, búsqueda y exportaciones" width="49%">
  <img src="docs/img/opciones-avanzadas.png" alt="Opciones avanzadas: idioma, vocabulario, traducción, marcas por palabra e identificación de hablantes" width="49%">
</p>
<p align="center"><sub>Resultado con hablantes identificados y opciones avanzadas. Capturas hechas con el servidor de pruebas <code>scripts/e2e_server.py</code> (modelos simulados, audio de prueba).</sub></p>

## Funciones

- Enlaces de YouTube, Instagram, TikTok, X y Twitter, y de cualquier otro sitio de
  vídeo admitido por yt-dlp (Vimeo, Twitch, Dailymotion, SoundCloud...).
- Varios enlaces o archivos a la vez: se procesan en una cola por orden de llegada
  que muestra cuántos trabajos hay por delante.
- Archivos locales de audio y vídeo.
- Aceleración mediante GPU NVIDIA CUDA, con retorno a CPU cuando corresponda.
- Perfiles Rápido, Equilibrado y Preciso para elegir entre velocidad y exactitud.
- Calidad de descarga configurable para reducir tiempo y consumo de red.
- Ajuste automático y conservador del tamaño de lote según la VRAM disponible.
- Cola de una sola transcripción GPU para evitar saturar la memoria gráfica.
- Los modelos recientes se mantienen cargados para cambiar de perfil sin esperar
  y se liberan tras 15 minutos sin uso.
- Opciones avanzadas: idioma del audio, vocabulario (nombres propios, siglas),
  traducción al inglés y marcas de tiempo por palabra.
- Identificación de hablantes («Hablante 1», «Hablante 2»...) para entrevistas,
  reuniones y pódcast, en local y sin cuentas ni tokens. Ver más abajo.
- Reutilización inmediata de transcripciones anteriores para el mismo enlace y perfil.
- Progreso basado en bytes descargados y segundos de audio procesados.
- Estimación del tiempo restante y cancelación de trabajos.
- Exportación a TXT por párrafos, Markdown con tiempos, subtítulos SRT y VTT
  legibles (máximo dos líneas de 42 caracteres y 6 segundos) y JSON.
- En vídeos de YouTube, cada marca de tiempo abre el vídeo en ese momento.
- Los trabajos fallidos quedan en el historial con su error y se pueden reintentar.
- Historial local de hasta 1.000 transcripciones activas. Los trabajos fallidos y las
  versiones anteriores protegidas se guardan aparte.
- Reproductor de audio junto al texto: cada marca de tiempo lleva a ese momento y la
  frase que suena se resalta.
- Corrección del texto y de los nombres de los hablantes desde la interfaz. Al
  guardar se regeneran todas las exportaciones.
- Búsqueda dentro de la transcripción abierta, con resaltado y recuento.
- Resumen, puntos clave y capítulos con un modelo local de
  [Ollama](https://ollama.com), si está instalado. Ver más abajo.
- Biblioteca por páginas de 20 resultados y búsqueda dentro de todos los textos.
- Recuperación de borradores al cambiar de vídeo o recargar la misma pestaña.
- Recuperación del último trabajo al recargar la página y avisos de desconexión.
- Opción para volver a transcribir sin reutilizar el resultado guardado.
- Interfaz en español, modo oscuro y diseño adaptable.
- Limpieza automática de los archivos temporales.

## Cómo funciona

```mermaid
flowchart LR
  W["Interfaz web (React, :5187)"] --> API["API FastAPI (:8187)"]
  CLI["CLI transcriber"] --> P
  API --> Q["Cola de trabajos"]
  Q --> P["Pipeline"]
  P --> D{"¿Enlace o archivo?"}
  D -- enlace --> Y["yt-dlp: solo el audio"]
  Y -. "si falla con TikTok o X" .-> C["Cobalt local (:9187)"]
  D -- archivo --> U["Subida (máx. 512 MiB)"]
  Y --> F["FFmpeg: WAV mono 16 kHz"]
  C --> F
  U --> F
  F --> T["faster-whisper / CTranslate2 (CUDA o CPU)"]
  T --> S["Hablantes: sherpa-onnx (opcional)"]
  S --> E["Exportaciones: TXT, MD, SRT, VTT, JSON"]
  E --> H[("Historial local")]
  E -. "botón Resumir" .-> O["Ollama local (opcional)"]
```

Todo se ejecuta en tu ordenador: los vídeos solo se solicitan a la plataforma original o al
descargador Cobalt local, y los modelos se guardan en `models/`.

## Iniciar en Windows sin Codex

Codex no es necesario para usar el programa.

### En este ordenador

Haz doble clic en:

**`Iniciar VideoTranscriber.bat`**

El iniciador comprueba los requisitos, instala lo que falte dentro del proyecto,
arranca los tres servicios y abre automáticamente:

[http://127.0.0.1:5187](http://127.0.0.1:5187)

La ventana de terminal debe permanecer abierta. Para detener la aplicación, ciérrala
o pulsa `Ctrl+C`.

### En otro ordenador

Instala una sola vez:

- [Git](https://git-scm.com/download/win)
- [Node.js LTS](https://nodejs.org/)
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- El controlador NVIDIA actualizado si se va a utilizar una GPU NVIDIA.

El iniciador utiliza pnpm directamente si está instalado. Si no lo encuentra,
lo prepara automáticamente mediante Corepack, incluido con Node.js.

Después descarga el proyecto:

```powershell
git clone https://github.com/edulabrador/VideoTranscriber.git
cd VideoTranscriber
```

Por último, haz doble clic en `Iniciar VideoTranscriber.bat`.

La primera preparación descarga las dependencias. La primera transcripción descarga
también el modelo de voz. Puede ocupar varios gigabytes y las siguientes ejecuciones
reutilizan todo lo descargado.

## Iniciar en macOS o Linux

Necesitas uv, pnpm (por ejemplo con `corepack enable pnpm`), FFmpeg/FFprobe y Python 3.11 o posterior.

```bash
git clone https://github.com/edulabrador/VideoTranscriber.git
cd VideoTranscriber
bash scripts/setup.sh   # dependencias, Cobalt fijado y archivos .env
pnpm dev
```

`bash scripts/setup.sh --prefetch-model` descarga además el modelo de voz por adelantado.

## Inicio manual

Si prefieres utilizar la terminal:

```powershell
pnpm dev
```

Servicios locales:

| Servicio | Dirección |
|---|---|
| Aplicación web | `http://127.0.0.1:5187` |
| API | `http://127.0.0.1:8187` |
| Descargador Cobalt | `http://localhost:9187` |

También existe una interfaz de terminal:

```powershell
uv run --project backend transcriber "https://www.instagram.com/reel/XXXXX/"
uv run --project backend transcriber video.mp4 --profile precise --language es --prompt "Kubernetes, OpenAI"
uv run --project backend transcriber entrevista.mp3 --diarize --speakers 2 --word-timestamps
uv run --project backend transcriber --clean-orphans        # lista carpetas de output/ sin historial
uv run --project backend transcriber --clean-orphans --yes  # y las borra
```

Otras opciones de la CLI: `--audio-quality`, `--translate`, `--cookies`, `--output-dir`,
`--no-history` y `--no-clipboard` (consulta `transcriber --help`).

Los resultados creados con `--no-history` se marcan como conservados a propósito, así
que `--clean-orphans` nunca los borra. La terminal y la aplicación pueden usarse a la
vez: el historial se protege con un bloqueo compartido.

## ¿Se puede ejecutar directamente desde GitHub?

No puede ejecutarse la aplicación completa dentro de GitHub Pages. Pages solo sirve
archivos estáticos y no admite el backend Python, la descarga de vídeos ni el uso de
la GPU local.

GitHub Actions sí puede ejecutar pruebas automáticas, pero sus máquinas son temporales
y no están pensadas para mantener esta aplicación disponible como servicio web.

Para ofrecerla públicamente habría que alojar el backend en un servidor externo. Eso
añadiría coste, límites, gestión de privacidad y probablemente una GPU de pago. Para
uso personal, la ejecución local es más privada, barata y rápida.

## Configuración

La configuración local está en `.env`. Este archivo nunca se sube a GitHub.

| Variable | Valor habitual | Función |
|---|---|---|
| `COOKIES_FILE` | vacío | Archivo `cookies.txt` para publicaciones que exigen sesión |
| `COBALT_API_URL` | `http://127.0.0.1:9187` | Descargador local opcional. Solo se usa si yt-dlp falla con TikTok o X |
| `MODEL_SIZE` | `auto` | Modelo de faster-whisper. `auto` usa `large-v3-turbo` |
| `DEVICE` | `auto` | Selección entre `cuda` y `cpu` |
| `COMPUTE_TYPE` | `auto` | Precisión de cálculo |
| `BATCH_SIZE` | `0` | `0` ajusta los lotes automáticamente según la VRAM |
| `BEAM_SIZE` | `1` | Prioriza velocidad. `5` puede mejorar precisión y tarda más |
| `MAX_CACHED_MODELS` | `2` | Modelos que se conservan entre trabajos. En CUDA solo el activo ocupa VRAM |
| `MODEL_IDLE_UNLOAD_SECONDS` | `900` | Libera los modelos tras ese tiempo sin uso. `0` los mantiene |
| `MAX_CONCURRENT_DOWNLOADS` | `2` | Trabajos que descargan o preparan audio a la vez. El resto espera su turno en la cola |
| `MAX_HISTORY_ENTRIES` | `1000` | Transcripciones activas. Al superarlo se borra la más antigua y sus archivos. Las versiones anteriores protegidas no cuentan para el límite |
| `MAX_FAILED_ENTRIES` | `20` | Trabajos fallidos que se recuerdan, aparte del límite anterior |
| `MAX_UPLOAD_BYTES` | `536870912` | Tamaño máximo de una subida (512 MiB) |
| `KEEP_AUDIO` | `true` | Guarda una copia ligera del audio (unos 20 MB por hora) para escucharla |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Servidor local de Ollama para los resúmenes. Vacío oculta la función |
| `OLLAMA_MODEL` | vacío | Modelo de Ollama. Vacío usa el primero instalado |
| `DIARIZATION_THRESHOLD` | `0.5` | Agrupación de voces cuando no se indica el número de hablantes. Más alto, menos hablantes |

La configuración optimizada de este ordenador está guardada únicamente en su `.env`
local. El repositorio mantiene valores automáticos compatibles con otros equipos.

### Perfiles y rendimiento

- **Rápido** usa el modelo `small` y prioriza terminar antes.
- **Equilibrado** usa la configuración local (`MODEL_SIZE`, por defecto `large-v3-turbo`). Es la opción recomendada para uso normal.
- **Preciso** usa `large-v3`, una búsqueda más exhaustiva y un lote limitado para proteger la VRAM.

La calidad Compacta descarga audio de menor tamaño. Equilibrada ofrece un término
medio y Máxima conserva la mejor fuente disponible. Una transcripción ya guardada
se reutiliza cuando coinciden el enlace y el perfil, siempre que la calidad empleada
sea igual o superior a la solicitada.

La aplicación no modifica frecuencias, voltajes, ventiladores ni límites de potencia.
CUDA utiliza los mecanismos normales del controlador NVIDIA. Aun así, cualquier
tarea intensiva puede elevar temporalmente el uso y la temperatura del equipo.

### Identificación de hablantes

Activa **Identificar quién habla** en las opciones avanzadas, o usa `--diarize` en la
terminal. Cada fragmento del texto se etiqueta como «Hablante 1», «Hablante 2»...,
numerados por orden de aparición. Las etiquetas aparecen en la vista, al copiar y en
todas las exportaciones: párrafos con nombre en TXT y Markdown, `[Hablante 1]` al
cambiar de turno en SRT y etiquetas de voz `<v Hablante 1>` en VTT.

Se basa en [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) con el modelo de
segmentación de pyannote 3.0 (licencia MIT) y un modelo de huella de voz WeSpeaker
entrenado con VoxCeleb. Funciona con ONNX Runtime, sin PyTorch ni token de Hugging
Face. La primera vez descarga unos 33 MB en `models/diarization/` y comprueba su
huella SHA-256.

Consejos:

- **Indica el número de hablantes si lo sabes.** Es mucho más fiable. Sin él, el
  número se estima con `DIARIZATION_THRESHOLD`, y en una grabación de prueba con
  cuatro voces el valor por defecto detectó solo dos.
- Combínalo con **marcas por palabra** para que los cambios de turno dentro de una
  misma frase se separen correctamente.
- Se ejecuta en CPU: cuenta con unos 5 a 10 segundos por minuto de audio en un
  procesador de cuatro núcleos.
- Las voces que se solapan se asignan a quien más habla en ese tramo.

### Resúmenes con IA local

Si tienes [Ollama](https://ollama.com) en marcha con algún modelo (por ejemplo
`ollama pull llama3.2`), aparece el botón **Resumir** bajo la transcripción. Genera un
resumen, los puntos clave y capítulos con marcas de tiempo, y lo guarda como
`summary.md` junto al resto de exportaciones. Todo ocurre en tu ordenador. Las
transcripciones largas se resumen por partes. Si las notas no caben juntas, se
combinan en varias rondas conservando su orden. Con un modelo
pequeño en CPU puede tardar varios minutos: el resumen se genera en segundo plano,
muestra qué parte se está procesando y se puede cancelar. Si corriges la
transcripción después, la interfaz avisa de que el resumen ha quedado desactualizado.
La calidad depende del modelo que elijas y, como en cualquier resumen automático,
conviene revisarlo.

<details>
<summary><strong>Fiabilidad y recuperación</strong></summary>

El progreso distingue consulta del vídeo, descarga del audio, preparación del archivo,
espera en cola, carga o descarga del modelo y transcripción. En YouTube se muestra
el idioma y formato de la pista original cuando se identifica con confianza; en caso
contrario se avisa de que se usa la pista por defecto.

La casilla **Volver a transcribir** ignora la caché. Al terminar con éxito, el resultado
nuevo sustituye al anterior con los mismos ajustes. Si ya corregiste el texto o
guardaste un resumen, la biblioteca conserva el anterior con la etiqueta **Versión
anterior**. Estas versiones y su audio ocupan espacio hasta que decidas eliminarlas.
Los resultados anteriores a una
actualización del procesamiento, o creados con otro modelo o búsqueda, no se reutilizan
automáticamente. Siguen disponibles para abrir y exportar desde el historial.

Al corregir, la aplicación guarda en esta pestaña solo los cambios de texto y
nombres. Guarda la corrección antes de cerrar la pestaña. Si el navegador bloquea
el almacenamiento, el borrador se mantiene en memoria hasta recargar. Si otra
pestaña ha guardado cambios, puedes revisarlos antes de volver a guardar.
La edición se publica junto con los cinco formatos y el recuento de palabras.

Al abrir la biblioteca se prepara un índice de búsqueda en memoria. Si buscas antes
de que se complete, la primera consulta puede tardar unos segundos.

Al recargar el navegador se recupera el último trabajo. Si se pierde la conexión,
la interfaz avisa y reintenta. Los resultados terminados se recuperan del disco
tras reiniciar el servidor. Los trabajos interrumpidos por el reinicio no se reanudan:
la interfaz indica que hay que volver a enviarlos.

En el historial puedes buscar por título, enlace o texto, abrir cualquier resultado,
copiarlo y exportarlo. Al eliminar una entrada puedes elegir si se borran también
sus archivos. La eliminación de archivos requiere confirmación y es completa o no
ocurre: si algún archivo está en uso (por ejemplo, el audio que se está reproduciendo
en Windows), no se toca nada y se explica el motivo. **Reintentar** un trabajo fallido
repite la petición original con el mismo perfil, calidad y opciones.

Si `history.json` se daña, no se sobrescribe: se guarda una copia como
`history.corrupt-<fecha>.json` y el historial se reconstruye a partir de las
transcripciones guardadas en `output/`. Las transcripciones y el historial se escriben
de forma atómica, así que un corte de luz no deja archivos a medias.

Las emisiones en directo que aún no han terminado se rechazan antes de descargar,
porque su descarga no acabaría nunca.

Las subidas admiten hasta **512 MiB** por defecto, configurable con `MAX_UPLOAD_BYTES`
en `.env`. La interfaz rechaza los archivos demasiado grandes antes de enviarlos y el
servidor los rechaza antes de leerlos. El servidor genera el nombre del archivo y
elimina las subidas incompletas.

Los instaladores fijan Cobalt al commit de `scripts/cobalt-ref.txt`. Si una instalación
existente usa otro commit, se detienen para que puedas revisar los cambios antes de
actualizarla. No actualizan ese componente automáticamente.

</details>

## Privacidad y archivos

La transcripción se realiza en el ordenador. Los vídeos solo se solicitan a la
plataforma original o al descargador Cobalt que se ejecuta localmente.

Estos directorios no se suben a GitHub:

- `models/`: modelos de reconocimiento.
- `output/`: textos y subtítulos generados.
- `temp/`: audio temporal. Al arrancar se limpian las carpetas abandonadas y se
  respetan los trabajos activos de otros procesos, incluida la terminal.
- `backend/data/`: historial.
- `.env`: configuración privada.

Los archivos temporales se eliminan al terminar o cancelar un trabajo.

### Acceso a los datos

El backend solo atiende a este ordenador. Comprueba la dirección del cliente, Host y Origin, y rechaza los encabezados de reenvío detectables. La interfaz y las llamadas locales habituales conservan su funcionamiento. Las peticiones remotas directas al historial, las transcripciones o las descargas se rechazan. Un túnel TCP que oculte el origen puede parecer un cliente local. Para compartir una instancia debe diseñarse una capa de autenticación explícita; no se debe ocultar el origen remoto detrás de un proxy local.

## Contenido que requiere iniciar sesión

Algunas publicaciones pueden exigir una sesión válida. Exporta las cookies de tu
navegador en formato Netscape y configura su ruta:

```env
COOKIES_FILE=C:\ruta\a\cookies.txt
```

No compartas ni subas ese archivo.

Los eventos de LinkedIn también requieren cookies de una cuenta con acceso al
vídeo. Exporta solo las de LinkedIn en formato Netscape y guarda el archivo fuera
del código publicado. Iniciar sesión en el navegador no autentica automáticamente
a VideoTranscriber. Tras cambiar `COOKIES_FILE`, reinicia la aplicación. Si la
sesión caduca, renueva el archivo; también puedes subir un vídeo que ya tengas.

## Estructura

```text
apps/web/          Interfaz React, TypeScript y Tailwind
backend/backend/   API FastAPI, CLI y motor de transcripción
backend/tests/     Pruebas del backend
scripts/           Preparación para macOS y Linux, parche de Cobalt, benchmark y servidor e2e
docs/              Guía de desarrollo y de uso desatendido
services/cobalt/   Dependencia descargada localmente. No se copia al repositorio
models/            Modelos locales
output/            Transcripciones guardadas
temp/              Archivos temporales
```

## Desarrollo y comprobaciones

```powershell
pnpm --filter web build
uv run --project backend --extra dev ruff check backend/backend backend/tests
uv run --project backend --extra dev pytest backend/tests -q
uv run --project backend --extra dev mypy --config-file backend/pyproject.toml backend/backend
pnpm --dir apps/web test
pnpm --dir apps/web lint
pnpm --dir apps/web e2e   # tras compilar; necesita FFmpeg y Chromium de Playwright
```

GitHub Actions ejecuta estas comprobaciones y la compilación web en cada push y PR,
además de dos trabajos más lentos:

- **models**: transcribe una grabación real con el modelo `tiny` de Whisper e
  identifica sus hablantes con los modelos reales. Detecta roturas al actualizar
  faster-whisper, CTranslate2 o sherpa-onnx. En local se activa con
  `VIDEO_TRANSCRIBER_MODEL_TEST=1`.
- **e2e**: la interfaz compilada maneja la API real en Chromium, con los modelos
  simulados por `scripts/e2e_server.py`.

Dependabot propone cada semana la última versión de yt-dlp, que YouTube obliga a
actualizar a menudo. Las pruebas de red contra YouTube siguen siendo opcionales
(`VIDEO_TRANSCRIBER_LIVE_TEST=1`).

<details>
<summary><strong>Tiempos de procesamiento y benchmark</strong></summary>

En «Detalles de transcripción» se muestran los segundos de descarga o preparación
del archivo, espera en cola, carga del modelo, análisis y transcripción. Se guardan
también en el JSON exportado y en el registro del servidor. Los resultados antiguos
siguen funcionando, pero no tienen mediciones. Un resultado reutilizado conserva
los tiempos de su procesamiento original, no mide el acceso a la caché.

`audio_analysis` mide la llamada inicial al motor. `transcription` mide el consumo
de sus segmentos, incluida cualquier decodificación diferida por el motor.
`processing_total` va desde el inicio del procesamiento hasta antes de escribir los
archivos de exportación y el historial. No incluye la subida inicial ni la limpieza final.

La preparación de archivos admite cancelación y tiene un máximo de 600 segundos,
ajustable con `AUDIO_PREPARATION_TIMEOUT_SECONDS`. Se mantiene la normalización a
WAV mono de 16 kHz para preservar la compatibilidad con formatos de entrada.

Para comparar una primera ejecución con el modelo residente en memoria:

```powershell
uv run --project backend python scripts/benchmark.py "C:\ruta\audio.wav" --runs 2
```

El benchmark no añade entradas al historial personal y borra sus propios archivos
de salida al acabar. Usa la configuración y los modelos locales de la aplicación.

</details>

La documentación técnica adicional está en [docs/DEV_GUIDE.md](docs/DEV_GUIDE.md).

## Tecnologías y licencias

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper), reconocimiento de voz.
- [CTranslate2](https://github.com/OpenNMT/CTranslate2), ejecución optimizada en CPU y CUDA.
- [yt-dlp](https://github.com/yt-dlp/yt-dlp), descarga de medios.
- [Cobalt](https://github.com/imputnet/cobalt), descarga local alternativa para TikTok y X cuando yt-dlp falla. Se instala como proyecto separado y conserva su licencia AGPL-3.0.
- [PyAV](https://github.com/PyAV-Org/PyAV), lectura de audio y vídeo.
- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), identificación de hablantes con modelos de [pyannote](https://github.com/pyannote/pyannote-audio) y [WeSpeaker](https://github.com/wenet-e2e/wespeaker).
- FastAPI en el backend; React, TypeScript, Vite y Tailwind en la interfaz.

El código propio de VideoTranscriber utiliza la licencia [MIT](LICENSE).

<details>
<summary><strong>Dependencias revisadas de Cobalt</strong></summary>

Usa Node 20.19 o posterior y pnpm 11.25.0. Los instaladores aplican `scripts/cobalt-security.patch` sobre el commit fijado. Solo instalan la API y su módulo de versión con el bloqueo de `scripts/cobalt-api/pnpm-lock.yaml`. La interfaz de Cobalt y sus herramientas de desarrollo quedan fuera de la instalación. Se conservan las versiones nativas existentes. El instalador comprueba el bloqueo original o el de la instalación anterior antes de sustituirlo. Si encuentra cambios locales incompatibles, se detiene antes de sobrescribirlos.

En una instalación existente, con los procesos parados y tras actualizar el código, ejecuta en este orden `pnpm install --frozen-lockfile`, `node scripts/apply-cobalt-security.mjs`, `pnpm --dir services/cobalt install --frozen-lockfile` y `uv sync --project backend --locked`. Después puedes reiniciar la aplicación. No se cambian credenciales ni datos operativos.

El [aviso de `braces`](https://github.com/advisories/GHSA-vfj7-8cjw-p6xm) fue retirado el 23/10/2026 porque no se considera explotable en la práctica. Ya no se registra como vulnerabilidad pendiente.

</details>
