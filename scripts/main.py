import os
import datetime
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from dotenv import load_dotenv

from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters, ConversationHandler

from garminconnect import Garmin
from openai import AsyncOpenAI
from supabase import create_client, Client

# Inicializamos y cargamos variables de entorno (.env)
load_dotenv()

# Configuramos logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Instanciamos el cliente OpenAI
async_openai_client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))

# Inicializamos el cliente Supabase
supabase_url = os.getenv("SUPABASE_URL")
supabase_key = os.getenv("SUPABASE_KEY")
if not supabase_url or not supabase_key:
    logger.error("No se detectaron credenciales de Supabase en el .env")
supabase: Client = create_client(supabase_url, supabase_key) if supabase_url and supabase_key else None

SESSION_DIR = os.path.join(os.path.dirname(__file__), "..", ".garth_session")

def load_user_state(user_id: str) -> dict:
    if not supabase: return {}
    try:
        response = supabase.table("user_states").select("state").eq("user_id", str(user_id)).execute()
        if response.data:
            return response.data[0].get("state", {})
    except Exception as e:
        logger.error(f"Error cargando base de datos estado Supabase: {e}")
    return {}

def save_user_state(user_id: str, state: dict):
    if not supabase: return
    try:
        supabase.table("user_states").upsert({
            "user_id": str(user_id),
            "state": state
        }).execute()
    except Exception as e:
        logger.error(f"Error guardando estado en Supabase: {e}")

def download_garmin_session():
    if not supabase: return False
    try:
        response = supabase.table("garmin_sessions").select("session_data").eq("id", "primary").execute()
        if response.data:
            session_data = response.data[0].get("session_data", {})
            os.makedirs(SESSION_DIR, exist_ok=True)
            for filename, content in session_data.items():
                with open(os.path.join(SESSION_DIR, filename), "w") as f:
                    f.write(content)
            return True
    except Exception as e:
        logger.error(f"Error descargando sesión de Garmin de Supabase: {e}")
    return False

def upload_garmin_session():
    if not supabase or not os.path.exists(SESSION_DIR): return
    try:
        session_data = {}
        for filename in os.listdir(SESSION_DIR):
            filepath = os.path.join(SESSION_DIR, filename)
            if os.path.isfile(filepath):
                with open(filepath, "r") as f:
                    session_data[filename] = f.read()
        
        supabase.table("garmin_sessions").upsert({
            "id": "primary",
            "session_data": session_data
        }).execute()
    except Exception as e:
        logger.error(f"Error subiendo sesión de Garmin a Supabase: {e}")

# Prompt del Sistema Básico
SYSTEM_PROMPT = """
Eres un entrenador de élite y experto en fisiología del ejercicio, fuertemente influenciado por las filosofías de entrenamiento de Jack Daniels y Pete Pfitzinger. 
Tu objetivo es analizar los datos de entrenamiento históricos recientes del atleta y generar un plan de entrenamiento altamente personalizado para los próximos 7 días, adaptándote a su objetivo a largo plazo si lo precisa y a sus días disponibles para entrenar.

Directrices CRÍTICAS:
1. NO REALENTICES AL ATLETA: Si la base histórica del usuario (los ritmos que ya hace) es superior a la meta que se ha propuesto, NO programes entrenamientos más lentos o menos ambiciosos que su base actual. Mantén sus ritmos reales como mínimo, la meta es solo un "desde". ¡Jamás dictes regresiones de rendimiento!
2. Incluye un balance adecuado de entrenamiento aeróbico, sesiones de calidad (VO2 max o Umbral) y días de recuperación ajustados AL NÚMERO DE DÍAS que el usuario especifique que puede entrenar esta semana.
3. Basa tus recomendaciones de volumen e intensidad en su histórico de actividades base. Evalúa desde dónde parte.
4. Formatea tu respuesta con listas y viñetas claras, asegurando que sea un texto motivador y legible sin usar caracteres especiales extraños que interfieran con los bots de mensajería (evita abusar de *, _ u otros símbolos no alfanuméricos en exceso salvo para listas simples).
"""

# Estado de la conversación
ASKING_DAYS = 1

async def fetch_garmin_data(limit=50) -> str:
    """Extrae las actividades recientes y las resume."""
    try:
        email = os.getenv("GARMIN_EMAIL")
        password = os.getenv("GARMIN_PASSWORD")
        
        tokenstore = SESSION_DIR
        download_garmin_session()
        
        client = Garmin(email, password)
        try:
            client.login(tokenstore)
            logger.info("Sesión Garmin recuperada desde caché (Supabase).")
        except Exception:
            logger.warning("No se encontró sesión o ha caducado. Haciendo fallback a Login básico...")
            client.login()
        
        # Refrescamos Supabase por si hubo renovación de tokens
        upload_garmin_session()
        
        activities = client.get_activities(0, limit)
        
        summary = []
        for act in activities:
            type_key = act.get('activityType', {}).get('typeKey', '')
            if type_key in ['running', 'cycling']:
                distance_meters = act.get("distance", 0)
                duration_seconds = act.get("duration", 0)
                
                pace_min_km = 0
                if distance_meters > 0 and duration_seconds > 0:
                    km = distance_meters / 1000
                    mins = duration_seconds / 60
                    pace_min_km = round(mins / km, 2)

                summary.append({
                    "fecha": act.get("startTimeLocal", "Desconocida"),
                    "tipo": type_key,
                    "distancia_km": round((distance_meters or 0) / 1000, 2),
                    "duracion_minutos": round((duration_seconds or 0) / 60, 2),
                    "ritmo_medio_min_km": pace_min_km,
                    "fc_media": act.get("averageHR", 0),
                    "carga_aerobica": act.get("aerobicTrainingEffect", 0),
                    "carga_anaerobica": act.get("anaerobicTrainingEffect", 0)
                })
                
        return json.dumps(summary, indent=2)
    except Exception as e:
        logger.error(f"Error conectando a Garmin: {e}")
        return None

async def generate_plan(garmin_data: str, user_objective: dict, training_days: int) -> str:
    """Envía los datos a ChatGPT y devuelve el plan."""
    if not garmin_data or garmin_data == "[]":
        return "No pude encontrar actividades en los últimos meses. ¡Necesito ver tu esfuerzo para planificar el siguiente paso!"

    prompt = f"Analiza estos datos de mi histórico de entrenamiento de los últimos meses.\n"
    prompt += f"ESTA SEMANA QUIERO ENTRENAR: {training_days} DÍAS.\n\n"
    
    if user_objective and "meta" in user_objective:
        meta = user_objective["meta"]
        plazo = user_objective.get("plazo", "No especificado")
        prompt += f"OBJETIVO A LARGO PLAZO: Quiero alcanzar esta meta: '{meta}' en el plazo de: '{plazo}'.\n"
        prompt += "Ajusta estrictamente el plan semanal para la progresión hacia ESE objetivo observando mis métricas bases (y nunca yendo por debajo de mis marcas normales de rodaje).\n\n"
    else:
        prompt += "No tengo un objetivo a largo plazo especificado, asume mantenimiento y mejora aeróbica general.\n\n"
        
    prompt += f"DATOS DE GARMIN:\n{garmin_data}\n\n"
    prompt += "Genera el plan de la próxima semana."
    
    try:
        response = await async_openai_client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt}
            ],
            temperature=0.7
        )
        return response.choices[0].message.content
    except Exception as e:
        logger.error(f"Error con OpenAI: {e}")
        return f"Tu asistente IA (ChatGPT) está indispuesto: {e}"

async def analyze_progress(garmin_data: str, user_objective: dict) -> str:
    """Envía las últimas 5 actividades a ChatGPT para que evalúe del 1 al 10."""
    if not garmin_data or garmin_data == "[]":
        return "No hay suficientes datos recientes en tu reloj para hacer un análisis de progresión serio."

    if not user_objective or "meta" not in user_objective:
        return "⚠️ Para analizar tu progreso, primero necesito que me fijes una meta usando el comando `/objetivo`."

    meta = user_objective["meta"]
    fecha_creacion = user_objective.get("fecha_creacion", "Fecha desconocida")
    
    prompt = f"""
    Eres un auditor de rendimiento deportivo estricto. Analiza estas ÚLTIMAS 5 SESIONES REALES del atleta.
    
    Misión del Atleta: '{meta}'
    Establecida el: {fecha_creacion}
    
    DATOS RECIENTES DE ENTRENOS:
    {garmin_data}
    
    Tu única tarea es:
    1. Revisar si con estos ritmos, distancias y pulsaciones recientes es viable estadísticamente que consiga la meta en el plazo indicado.
    2. Señalar 1 fortaleza reciente y 1 área crítica a mejorar.
    3. Finalizar explícitamente y en mayúsculas con una NOTA FINAL del 1 al 10 sobre cómo va la preparación. Ejemplo: NOTA DE PROGRESO: 7/10.
    """
    
    try:
        response = await async_openai_client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3
        )
        return response.choices[0].message.content
    except Exception as e:
        logger.error(f"Error en analisis con OpenAI: {e}")
        return "Fallo en la matriz de análisis (OpenAI)."

async def set_objetivo_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Comando para setear la meta. Uso: /objetivo bajar de 40 en 10k en 2 meses"""
    user_id = str(update.message.from_user.id)
    args = context.args
    
    if not args:
        await update.message.reply_text(
            "⚠️ Uso incorrecto. Prueba mandando tu meta y el plazo. Ejemplo:\n"
            "`/objetivo Bajar de 40 min en 10k en 2 meses`", parse_mode="Markdown"
        )
        return
        
    texto_crudo = " ".join(args)
    # Una heuristica super basica es separar por " en " si existe. Pero para guardarlo
    # y devolverselo a un LLM es casi mejor guardar la string entera.
    # LLM es suficientemente listo para saber qué es objetivo y qué es plazo.
    nueva_meta = {
        "meta": texto_crudo,
        "plazo": "Inferido del texto por la IA",
        "fecha_creacion": datetime.date.today().isoformat()
    }
    
    save_user_state(user_id, nueva_meta)
    await update.message.reply_text(f"🎯 ¡Objetivo Registrado!\nMemoria actualizada: '{texto_crudo}'.\n\nA partir de hoy tu /miplan se basará en conseguir esto.")

async def miplan_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Primer paso de /miplan: Preguntar cuántos días."""
    reply_keyboard = [["3", "4", "5", "6", "7"]]
    
    await update.message.reply_text(
        "¡A planificar la semana! 🧠\n¿Cuántos días tienes pensado entrenar esta semana que entra?",
        reply_markup=ReplyKeyboardMarkup(
            reply_keyboard, one_time_keyboard=True, resize_keyboard=True
        ),
    )
    return ASKING_DAYS

async def miplan_generate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Recibe la cantidad de días y ejecuta el proceso de IA."""
    try:
        training_days = int(update.message.text.strip())
    except ValueError:
        await update.message.reply_text("Por favor, dime un NÚMERO entero de días.")
        return ASKING_DAYS

    # Quitar el teclado
    await update.message.reply_text(
        f"Anotado. Diseñando para {training_days} días de entreno.",
        reply_markup=ReplyKeyboardRemove(),
    )

    user_id = str(update.message.from_user.id)
    state = load_user_state(user_id)
    
    msg_objetivo = ""
    if "meta" in state:
        msg_objetivo = f"\n🎯 Teniendo en mente tu meta actual: {state['meta']}."
        
    await update.message.reply_text(f"🔄 Conectando con tu cuenta Garmin y extrayendo tu historial (últimas 50 sesiones)...{msg_objetivo}")
    
    garmin_data = await fetch_garmin_data()
    
    if garmin_data is None:
         await update.message.reply_text("⚠️ Fallo crítico en Garmin Connect.")
         return ConversationHandler.END
         
    await update.message.reply_text("🧠 Registros retrospectivos obtenidos. ChatGPT o1 está escribiendo el plan semanal...")
    
    plan = await generate_plan(garmin_data, state, training_days)
    
    # Enviar respuesta al chat
    try:
        await update.message.reply_text(plan) 
    except Exception as e:
        logger.error(f"Error enviando mensaje a Telegram: {e}")
        await update.message.reply_text("Logré hacer el plan, pero hubo un error de formato:\n" + plan)
        
    return ConversationHandler.END

async def miplan_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Cancela la petición del plan."""
    await update.message.reply_text("Planificación cancelada. 🏃‍♂️", reply_markup=ReplyKeyboardRemove())
    return ConversationHandler.END

async def analisis_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Evalúa progreso basándose en últimas 5 actividades."""
    user_id = str(update.message.from_user.id)
    state = load_user_state(user_id)
    
    if "meta" not in state:
        await update.message.reply_text("⚠️ No has establecido ningún objetivo. Usa `/objetivo Bajar de 40...` primero.")
        return
        
    await update.message.reply_text(f"📊 Leyendo tus últimas 5 sesiones para evaluar tu progresión hacia: {state['meta']}...")
    
    # Extraemos solo las últimas 5 actividades relevantes
    garmin_data = await fetch_garmin_data(limit=10) # Pedimos 10 por si hubieran actividades vacías no validas
    
    if garmin_data is None:
         await update.message.reply_text("⚠️ Fallo crítico accediendo al reloj (Garmin Connect).")
         return
         
    # Extraemos de la API solo un subset truncado en JSON de cara a seguridad
    try:
        actividades_json = json.loads(garmin_data)
        ultimas_5 = actividades_json[:5] if len(actividades_json) > 5 else actividades_json
        data_string = json.dumps(ultimas_5, indent=2)
    except Exception:
        data_string = garmin_data
        
    evaluacion = await analyze_progress(data_string, state)
    
    # Enviar respuesta al chat
    try:
        await update.message.reply_text(evaluacion) 
    except Exception as e:
        logger.error(f"Error enviando mensaje a Telegram: {e}")
        await update.message.reply_text("Hubo un error de formato enviando la evaluación:\n" + evaluacion)

# --- SERVIDOR WEB FALSO PARA RENDER ---
class DummyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-type', 'text/plain')
        self.end_headers()
        self.wfile.write(b"Bot de PeterFit funcionando OK!")
        
    def log_message(self, format, *args):
        # Evitamos que ensucie los logs con cada peticion
        pass

def run_dummy_server():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(('0.0.0.0', port), DummyHandler)
    logger.info(f"Servidor web falso arrancado en el puerto {port} para engañar a Render.")
    server.serve_forever()

def main():
    token = os.getenv("TELEGRAM_TOKEN")
    if not token:
        logger.error("No se detectó TELEGRAM_TOKEN en el .env")
        return

    # Iniciar el servidor web falso en un hilo secundario (background thread)
    threading.Thread(target=run_dummy_server, daemon=True).start()

    application = ApplicationBuilder().token(token).build()
    
    # Conversation handler para miplan
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("miplan", miplan_start)],
        states={
            ASKING_DAYS: [MessageHandler(filters.TEXT & ~filters.COMMAND, miplan_generate)],
        },
        fallbacks=[CommandHandler("cancel", miplan_cancel)],
    )

    application.add_handler(CommandHandler("objetivo", set_objetivo_command))
    application.add_handler(CommandHandler("analisis", analisis_command))
    application.add_handler(conv_handler)

    logger.info("El bot 'Entrenador Personal' ha arrancado y está en escucha activa.")
    application.run_polling()

if __name__ == '__main__':
    main()
