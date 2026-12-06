import os
from dotenv import load_dotenv

load_dotenv()

GEMINI_API_KEY = os.getenv('GEMINI_API_KEY', '')
GROQ_API_KEY = os.getenv('GROQ_API_KEY', '')
DEFAULT_MODEL = os.getenv('GEMINI_MODEL', 'gemini-3.8-flash')
GROQ_MODEL = os.getenv('GROQ_MODEL', 'openai/gpt-oss-20b')
GROQ_VISION_MODEL = os.getenv('GROQ_VISION_MODEL', 'qwen/qwen3.8-27b')
PROVEDOR = os.getenv('PROVEDOR', 'groq').strip().lower()
PROMPT_VERSION = os.getenv('PROMPT_VERSION', 'v2').strip().lower()
EMBEDDING_PROVIDER = os.getenv('EMBEDDING_PROVIDER', 'google').strip().lower()
EMBEDDING_MODEL = os.getenv('EMBEDDING_MODEL', 'gemini-embedding-001').strip()
UPLOAD_EMBEDDING_PROVIDER = os.getenv('UPLOAD_EMBEDDING_PROVIDER', 'fastembed').strip().lower()
FASTEMBED_MODEL = os.getenv(
    'FASTEMBED_MODEL', 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
).strip()
CHROMA_PERSIST_DIR = os.getenv('CHROMA_PERSIST_DIR', 'dados/indice').strip()
RAG_MIN_SIMILARITY = float(os.getenv('RAG_MIN_SIMILARITY', '0.62'))

