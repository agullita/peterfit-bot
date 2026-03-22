# Directiva de Despliegue Online (Deploy SOP)

## Objetivo
Poner el bot de Telegram (PeterFit) en línea para que funcione 24/7 sin depender de la computadora local.

## Entradas Requeridas
1. Repositorio de código alojado en GitHub (o similar).
2. Credenciales del bot y APIs (`TELEGRAM_BOT_TOKEN`, `OPENAI_API_KEY`, credenciales de Garmin) configuradas como variables de entorno (Secrets) en el servidor.
3. Carpeta de sesión de Garmin (`.garth_session`) y estado de usuario (`user_state.json`).

## Trampas Conocidas y Retos (CRÍTICO)
- **Persistencia de Datos:** El bot usa Supabase (tablas `garmin_sessions` y `user_states`) para no perder la sesión de Garmin y las metas del usuario durante los reinicios del servidor.
  - *Nota:* Ya NO dependemos de archivos locales. Se puede desplegar libremente en entornos efímeros (serverless) como Render o Railway sin necesidad de discos persistentes (Persistent Volumes), ahorrando costos y complejidad.

## Pasos para el Despliegue (Render / Railway)

### 1. Preparar el Proyecto (Local)
1. **Archivo `requirements.txt`:** Asegurarse de que todas las dependencias estén listadas (ya tenemos `python-telegram-bot`, `garminconnect`, `openai`).
2. **Archivo `Procfile` o Comando de Inicio:** Indicar a la plataforma cómo iniciar el bot. En este caso: `python scripts/main.py`.
3. **Control de Versiones:** Inicializar git, hacer commit de los archivos (ignorando `.env`, `.venv`, `.garth_session` si se genera dinámicamente o subiendo una versión inicial segura). *Nota especial sobre `.garth_session`: si el login de Garmin requiere un paso interactivo, deberás generar estos tokens localmente y subirlos o usar variables de entorno para recrearlos.*

### 2. Configurar la Plataforma en la Nube (Ej. Render)
1. Crear una cuenta en Render (o iniciar sesión).
2. Crear un nuevo **Web Service** o **Background Worker** conectado a tu repositorio de GitHub. Para un bot que usa `polling`, un Background Worker es mejor.
3. En la configuración:
   - **Environment:** `Python 3`
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `python scripts/main.py`
4. **Variables de Entorno:** Asegúrate de añadir `TELEGRAM_TOKEN`, `GARMIN_EMAIL`, `GARMIN_PASSWORD`, `OPENAI_API_KEY`, `SUPABASE_URL` y `SUPABASE_KEY` a los Secrets/Variables de Entorno del entorno en la nube.

## Restricciones / Casos Borde
- *Nota: Asegurarse de que las credenciales de Supabase son correctas en la plataforma online.*
