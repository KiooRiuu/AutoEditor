# 🎬 AutoEditor - Editor Automático de Videos Local

Una aplicación web local completa y moderna para automatizar la edición de videos y producción de contenido para redes sociales, ejecutada de forma 100% privada en tu propia computadora.

---

## 🚀 Funcionalidades Implementadas

| # | Característica | Detalle Técnico |
|---|---|---|
| **1** | **Subir videos y audios** | Arrastrar y soltar con soporte multiformato (`.mp4`, `.mov`, `.mkv`, `.webm`, `.mp3`, `.wav`, etc.) y barra de progreso en tiempo real. |
| **2** | **Detectar mejores fragmentos** | Análisis de picos de energía acústica RMS (`astats`) con selección de los momentos de mayor impacto. |
| **3** | **Eliminar silencios y pausas** | Detección algorítmica con `silencedetect` y recorte sincronizado de audio y video mediante `filter_complex`. |
| **4** | **Crear Shorts, Reels y TikToks** | Recorte y re-escalado inteligente a formato vertical 9:16 (1080x1920) centrado a partir de los mejores momentos. |
| **5** | **Añadir subtítulos sincronizados** | Transcripción neuronal local automática con **faster-whisper** y quemado estilizado de subtítulos con contorno y fondo. |
| **6** | **Aplicar zooms y transiciones** | Efecto dinámico Ken Burns (`zoompan`) y fundidos de entrada/salida (*fade in/out*) en video y audio. |
| **7** | **Añadir música de fondo** | Mezcla y looping automático de audios (`amix` + `aloop`) con control de volumen proporcional. |
| **8** | **Exportar automáticamente en 1080p** | Renderizado H.264/AAC con optimización para streaming web (`+faststart`) a 1080p, 720p o 4K y FPS configurables. |
| **9** | **Procesar varios videos por lotes** | Selección múltiple de videos con cola de trabajos, monitor de progreso por etapas y WebSocket en tiempo real. |

---

## 🛠️ Requisitos Previos

1. **Python 3.10+** (recomendado 3.11 o 3.12+)
2. **FFmpeg**: Motor de procesamiento multimedia.

> [!TIP]
> Si no tienes FFmpeg instalado en Windows, simplemente haz doble clic en `install_ffmpeg.bat` o ejecuta:
> ```powershell
> winget install Gyan.FFmpeg
> ```

---

## 🏁 Inicio Rápido

### En Windows (1 solo clic):
Haz doble clic en el archivo:
```text
start.bat
```
El script creará automáticamente el entorno virtual `venv`, instalará las dependencias necesarias e iniciará la aplicación en tu navegador en:
👉 **`http://localhost:8000`**

---

### Inicio Manual:

```powershell
# 1. Entrar al directorio
cd c:\Users\ADMIN\Documents\Aprendizaje\auto-editor

# 2. Crear y activar entorno virtual
python -m venv venv
.\venv\Scripts\activate

# 3. Instalar librerías
pip install -r requirements.txt

# 4. Iniciar backend
python backend\main.py
```

---

## 📁 Estructura del Proyecto

```text
auto-editor/
├── backend/
│   ├── main.py          # Servidor FastAPI, endpoints REST y WebSockets
│   └── processing.py    # Motor de edición con FFmpeg y transcripción Whisper
├── frontend/
│   ├── index.html       # Interfaz responsiva con pestañas (Subir, Procesar, Resultados)
│   ├── style.css        # Tema oscuro moderno con animaciones y micro-interacciones
│   └── app.js           # Lógica cliente, drag & drop, WebSocket y reproductor
├── uploads/             # Archivos originales subidos
├── output/              # Videos finales exportados
├── temp/                # Archivos temporales de renderizado (auto-limpiables)
├── install_ffmpeg.bat   # Script auxiliar para instalar FFmpeg en Windows
├── requirements.txt     # Dependencias Python
├── start.bat            # Script de arranque automático
└── README.md            # Documentación general
```

---

## 🖥️ Flujo de Uso

1. **Subir**: Arrastra uno o más videos a la zona de carga. Si deseas música de fondo, sube también un archivo de audio (`.mp3` o `.wav`).
2. **Configurar**: Ve a la pestaña **Procesar**, selecciona el o los videos de la lista y activa las funciones deseadas (eliminar silencios, subtítulos, shorts verticales, música, etc.).
3. **Procesar**: Haz clic en **Procesar** o **Procesar Lote**. Se abrirá la pestaña de **Resultados** donde verás el progreso porcentual y la etapa exacta del pipeline.
4. **Previsualizar y Descargar**: Mira la vista previa en el reproductor integrado o descarga directamente los videos editados en 1080p.

