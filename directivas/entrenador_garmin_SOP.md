# Directiva: Entrenador Personal Garmin + Gemini

## Objetivo General
Crear un bot de Telegram que recupere los datos de entrenamiento de los últimos 7 días de Garmin Connect y utilice Gemini 1.5 Pro para generar un plan de entrenamiento semanal personalizado basado en las metodologías de Jack Daniels o Pfitzinger.

## Entradas (Inputs)
- Comando de Telegram `/objetivo [texto del reto] [fecha]`.
- Comando de Telegram `/miplan` disparado por el usuario.
- Histórico de cuenta Garmin (hasta 90 días recientes).
- Credenciales:
  - `TELEGRAM_TOKEN`: Token del bot de Telegram.
  - `GARMIN_EMAIL`: Correo de la cuenta de Garmin.
  - `GARMIN_PASSWORD`: Contraseña de Garmin.
  - `GEMINI_API_KEY`: Clave de API de Google Gemini.

## Salidas (Outputs)
- Mensaje en Telegram con confirmación al marcar un `/objetivo`.
- Mensaje en Telegram con el plan de entrenamiento para la próxima semana formateado en Markdown basándose en el objetivo y el histórico.

## Lógica y Pasos
- `/objetivo [meta] [plazo]`: Guarda la intención a largo plazo en la base de datos de Supabase (`user_states`). Por ejemplo: `/objetivo Bajar de 40 en 10k en 3 meses`.
- `/analisis`: Envía a ChatGPT las últimas 5 actividades registradas y el objetivo guardado. Devuelve una evaluación del 1 al 10 sobre si el usuario está encaminado para conseguir la meta en el plazo impuesto.
- `/miplan`: Detona un recomendador interactivo que recupera hasta 50 rutinas del historial y la meta, pide al usuario el número de días disponibles y genera el plan semanal.arla al contexto.
3. **Autenticación en Garmin:** Conectar con la API de Garmin Connect utilizando los tokens cacheados de la librería `garth`.
4. **Extracción de Datos:** Obtener las actividades buscando retrospectivamente un máximo de 90 días y extraer métricas clave formatadas.
5. **Construcción del Prompt para Gemini:**
   - Rol: Experto en fisiología del ejercicio (Jack Daniels / Pfitzinger).
   - Contexto: Meta a largo plazo indicada por el usuario y su histórico de los últimos 90 días en formato JSON resumido.
   - Instrucción: Analizar la base de los 90 días y proponer los entrenamientos de los próximos 7 días para progresar hacia el objetivo del usuario.
5. **Invocación a Gemini:** Interfaz genai de Google (`google-generativeai`) usando `gemini-1.5-pro` aportando las instrucciones en el `system_instruction`.
6. **Envío del Plan:** Enviar la respuesta devuelta a través de Telegram.

## Restricciones y Casos Borde (Trampas Conocidas)
- **Regresión por GPT-4o (Cuidado con los ritmos):** Si el objetivo es poco ambicioso, el modelo por defecto bajará los ritmos del rodaje. Se ha incorporado una directiva estricta en el Prompt: "NO REALENTICES AL ATLETA. Mantén sus ritmos reales como mínimo... jamás dictes regresiones".
- **Comandos Interactivos (`/miplan`):** La solicitud del plan semanal detona un `ConversationHandler` que espera el número de días. No inyectar prompts que rompan este estado `ASKING_DAYS`.
- **Bloqueo por MFA de Garmin / Límite de Peticiones:** El inicio de sesión con email y contraseña en la inicialización (sin tokens cacheados) dispara alertas y prompts de MFA que en un servidor tiran el proceso. 
  - *Mitigación:* Se ejecuta `scripts/setup_garmin_session.py` localmente y de forma interactiva la primera vez. Este script maneja la solicitud de MFA, genera los tokens localmente y los sube de inmediato a **Supabase**. El script principal `main.py` descarga esta sesión desde Supabase antes de interactuar con Garmin.
- **Formateo Markdown de Telegram:** Telegram (`ParseMode.MARKDOWN_V2`) es muy estricto con los caracteres especiales (`.`, `-`, `>`, etc.). Si Gemini los devuelve y no se escapan correctamente, Telegram rechaza enviar el mensaje.
  - *Mitigación:* Se enviará sin el ParseMode estricto asumiendo una representación plana si el formateo da problemas, o se indicará explícitamente a Gemini en el prompt que limite la marcación compleja.
