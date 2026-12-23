# Gemini Video

Aplicación de escritorio para Arch Linux / Omarchy, con interfaz WebView y respaldo GTK. Permite consultar Gemini con texto o vídeo, abrir informes locales y explorar representaciones de fútbol. Las visualizaciones representan datos devueltos por el modelo: las posiciones y reconstrucciones aproximadas no son tracking métrico ni mediciones de campo verificadas.

## Ejecutar

El proyecto se desarrolló con Python 3.14, Google GenAI SDK 3.12.0, pywebview 6.2.1, GTK/WebKit, FFmpeg/FFplay, PyGObject, Pycairo, Pango y librsvg. Para una instalación local se necesita el entorno gráfico y los componentes nativos correspondientes. El entorno virtual no forma parte del repositorio. Usa un entorno virtual con acceso a las bibliotecas GTK del sistema, e instala las dependencias Python compatibles con tu distribución. Playwright y Chromium son opcionales para pruebas de navegador; Node.js ejecuta las pruebas JavaScript. Esta lista describe el entorno de referencia, no certifica una instalación nueva en otras distribuciones.

Desde el checkout y con las dependencias instaladas:

```sh
.venv/bin/python -m gemini_video --help
.venv/bin/python -m gemini_video --webview-demo   # datos sintéticos, sin Gemini
.venv/bin/python -m gemini_video --browser-demo   # simulador local, loopback
.venv/bin/python -m gemini_video                 # modo normal
.venv/bin/python -m gemini_video --gtk           # respaldo GTK
```

El generador opcional `scripts/make-launcher.py --webview` imprime una entrada de escritorio adaptada a la ruta del checkout; no registra ni instala el lanzador.

## Datos y credenciales

Introduce las claves solo en Ajustes de la aplicación local. Las claves están separadas por proyecto y se guardan fuera del repositorio con permisos de usuario; nunca las imprimas, exportes ni confirmes por chat. Utiliza el modo simulado para probar sin cargos. En modo normal una acción explícita puede llamar a Gemini y consumir cuota. No se repite automáticamente una generación. Las estimaciones de coste no son facturas.

Los informes, vídeos, exportaciones, archivos de configuración y capturas no forman parte del código público. No publiques material de terceros ni informes reales. Los ejemplos incluidos en el código de pruebas son sintéticos.

## Verificación offline

Con las dependencias del entorno de referencia:

```sh
mkdir -p scratch/test-home scratch/test-exports
UX_TEST_DIR="$PWD/scratch/test-exports" .venv/bin/python -B -m unittest discover -s tests -q
node tests/ux_clips_motion.cjs
node tests/ux_clips_time.cjs
node tests/ux_clips_reconstruction.cjs
.venv/bin/python -B scripts/analyst-ux-check.py
```

La suite Python suministra los fixtures de entrada a las pruebas Node que los requieren. Los recorridos gráficos aislados necesitan sockets locales, Chromium o GTK/WebKit según el caso. Las pruebas deben ejecutarse con HOME/XDG desechables y credenciales ficticias; no usar configuración personal. El código de la aplicación y las pruebas sintéticas se conservan; las evidencias de sesiones y los scripts asociados a informes privados se mantienen fuera del repositorio público.

Ver [CONTRIBUTING.md](CONTRIBUTING.md) para el flujo de revisión y publicación.
