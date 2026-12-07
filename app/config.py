import os
from dotenv import load_dotenv

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0"))

def get_llm():
    """The single place where the LLM is created. Every node will call this."""
    if not GROQ_API_KEY or GROQ_API_KEY == "paste_your_key_here":
        raise RuntimeError("GROQ_API_KEY is missing. Add your key to the .env file.")

    from langchain_groq import ChatGroq

    return ChatGroq(
        model=GROQ_MODEL,
        temperature=LLM_TEMPERATURE,
        api_key=GROQ_API_KEY,
    )