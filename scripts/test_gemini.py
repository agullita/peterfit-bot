import os
from dotenv import load_dotenv
import google.generativeai as genai

load_dotenv()
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

try:
    model = genai.GenerativeModel("gemini-1.5-pro")
    print(model.generate_content("Hola, dime que funcionas").text)
    print("ALL GOOD!")
except Exception as e:
    import traceback
    traceback.print_exc()
