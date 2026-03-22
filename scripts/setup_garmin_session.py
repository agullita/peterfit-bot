import os
import logging
from dotenv import load_dotenv
from garminconnect import Garmin
from supabase import create_client, Client

# Configuramos logging para ver el progreso del login
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')
logger = logging.getLogger(__name__)

def setup_garmin_session():
    """Realiza un login manual e interactivo y guarda el token en caché."""
    load_dotenv()
    
    email = os.getenv("GARMIN_EMAIL")
    password = os.getenv("GARMIN_PASSWORD")
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_key = os.getenv("SUPABASE_KEY")
    
    if not email or not password:
        logger.error("Por favor, rellena GARMIN_EMAIL y GARMIN_PASSWORD en tu archivo .env")
        return

    # Usaremos una carpeta separada para almacenar el token
    tokenstore = os.path.join(os.path.dirname(__file__), "..", ".garth_session")
    
    try:
        logger.info(f"Intentando conectar con servidor de Garmin para el usuario: {email}")
        
        # Iniciamos instancia de garmin
        client = Garmin(email, password)
        
        # Garmin().login() hace la petición. Si detecta MFA, la misma garth library 
        # interceptará y pedirá el PIN alfanumérico por consola usando input() nativo de Python.
        client.login()
        
        # Si llegamos aquí, el login ha sido un éxito (con o sin PIN).
        logger.info("¡Login exitoso! Guardando sesión localmente...")
        
        # Salvar datos usando el cliente garth que se encuentra "bajo el capó" de garminconnect
        client.garth.dump(tokenstore)
        
        logger.info(f"Sesión guardada en el directorio: {tokenstore}")
        
        if supabase_url and supabase_key:
            logger.info("Subiendo sesión a Supabase para persistencia en la nube...")
            supabase: Client = create_client(supabase_url, supabase_key)
            session_data = {}
            for filename in os.listdir(tokenstore):
                filepath = os.path.join(tokenstore, filename)
                if os.path.isfile(filepath):
                    with open(filepath, "r") as f:
                        session_data[filename] = f.read()
            supabase.table("garmin_sessions").upsert({
                "id": "primary",
                "session_data": session_data
            }).execute()
            logger.info("✅ Sesión de Garmin respaldada en Supabase correctamente.")
        else:
            logger.warning("No hay credenciales de Supabase en .env. Cuidado con perder la sesión local.")

        logger.info("Ya puedes ejecutar main.py tranquilamente en el bot de telegram.")

    except Exception as e:
        logger.error(f"Falla crítica en proceso de autenticación: {e}")

if __name__ == "__main__":
    print("-----------------------------------------------------------------")
    print(" Garmin MFA Login Setup ")
    print("-----------------------------------------------------------------")
    print("ATENCIÓN: Si tienes MFA activado en Garmin, recibirás un SMS/Mail")
    print("Míralo y escribe ese código aquí cuando el prompt lo pida.\n")
    setup_garmin_session()
