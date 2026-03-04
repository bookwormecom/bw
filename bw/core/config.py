import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# OpenAI Configuration
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536

# Chunking Configuration
CHUNK_SIZE_TOKENS = 500  # Target chunk size in tokens
CHUNK_OVERLAP_TOKENS = 50  # Overlap between chunks in tokens

# Cost estimation (text-embedding-3-small is $0.02 per 1M tokens)
EMBEDDING_COST_PER_MILLION_TOKENS = 0.02

# Output Configuration
OUTPUT_DIR = "output"

# Supported file extensions
SUPPORTED_EXTENSIONS = {".pdf", ".epub", ".docx", ".txt"}

# License types for metadata
LICENSE_PUBLIC_DOMAIN = "public_domain"
LICENSE_PREMIUM = "premium"