import openai
from typing import List, Dict, Any
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))
from models import Chunk, EmbeddedChunk
from config import OPENAI_API_KEY, EMBEDDING_MODEL, EMBEDDING_DIMENSIONS
import uuid
from cryptography.fernet import Fernet
import base64
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

class Embedder:
    """Handles batch embedding of text chunks using OpenAI with hierarchical RAG and encryption."""

    def __init__(self):
        if not OPENAI_API_KEY:
            raise ValueError("OPENAI_API_KEY not found. Please set it in your .env file.")

        # Temporarily unset SSL_CERT_FILE to avoid OpenAI client SSL issues
        import os
        ssl_cert_backup = os.environ.get('SSL_CERT_FILE')
        if 'SSL_CERT_FILE' in os.environ:
            del os.environ['SSL_CERT_FILE']

        try:
            self.client = openai.OpenAI(api_key=OPENAI_API_KEY)
            # Load Master Key from secure vault (.env) - simulates AWS KMS / Vercel Secure Env
            self.cipher = self._load_master_key()
        finally:
            # Restore SSL_CERT_FILE if it was set
            if ssl_cert_backup:
                os.environ['SSL_CERT_FILE'] = ssl_cert_backup

    def _load_master_key(self) -> Fernet:
        """Load the VECTOR_ROTATION_KEY from secure vault (.env)."""
        key_env = os.getenv('VECTOR_ROTATION_KEY')
        if not key_env:
            # Generate a new secure key if none exists (first-time setup)
            print("VECTOR_ROTATION_KEY not found. Generating new secure key...")
            new_key = Fernet.generate_key()
            # Save to .env file (simulates adding to secure vault)
            env_path = os.path.join(os.path.dirname(__file__), '.env')
            with open(env_path, 'a') as f:
                f.write(f'\nVECTOR_ROTATION_KEY={new_key.decode()}\n')
            print(f"New VECTOR_ROTATION_KEY saved to .env file.")
            return Fernet(new_key)

        # Fernet expects the base64-encoded string directly
        return Fernet(key_env.encode())

    def encrypt_text(self, text: str) -> str:
        """Encrypt text using symmetric encryption."""
        if not text:
            return ""
        return self.cipher.encrypt(text.encode()).decode()

    def decrypt_text(self, encrypted_text: str) -> str:
        """Decrypt text using symmetric encryption."""
        if not encrypted_text:
            return ""
        return self.cipher.decrypt(encrypted_text.encode()).decode()

    def summarize_chunk(self, text: str) -> str:
        """
        Generate a 1-sentence summary of the chunk using GPT-4o-mini.
        This enables hierarchical RAG - embedding summaries instead of raw text.
        """
        if not text or len(text.strip()) < 10:
            return "Short text chunk with minimal content."

        try:
            prompt = f"Summarize this text in exactly 1 sentence, capturing the main idea: {text[:1000]}"  # Limit input to avoid token limits

            response = self.client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=100,
                temperature=0.3
            )

            summary = response.choices[0].message.content.strip()
            return summary if summary else "Summary generation failed."
        except Exception as e:
            print(f"Warning: Failed to summarize chunk: {e}")
            return f"Text chunk about {len(text)} characters."

    def embed_chunks(self, chunks: List[Chunk], book_title: str = None,
                    license_type: str = "public_domain") -> List[EmbeddedChunk]:
        """
        Embed a list of chunks using hierarchical RAG approach:
        1. Summarize each chunk with GPT-4o-mini
        2. Embed the summaries (not raw text) for better semantic search
        3. Encrypt the raw text for zero-text storage

        Args:
            chunks: List of Chunk objects to embed
            book_title: Title of the book for metadata
            license_type: License type for metadata ("public_domain" or "premium")

        Returns:
            List of EmbeddedChunk objects with embeddings, summaries, and encrypted text
        """
        if not chunks:
            return []

        # Generate a unique book ID
        book_id = str(uuid.uuid4())

        print("Generating summaries for hierarchical RAG...")
        # Generate summaries for each chunk
        summaries = []
        encrypted_texts = []

        for i, chunk in enumerate(chunks):
            summary = self.summarize_chunk(chunk.text)
            encrypted_text = self.encrypt_text(chunk.text)
            summaries.append(summary)
            encrypted_texts.append(encrypted_text)
            if (i + 1) % 5 == 0 or i == len(chunks) - 1:
                print(f"Summarized {i + 1}/{len(chunks)} chunks")

        # Embed summaries instead of raw text (hierarchical RAG)
        embeddings = self._batch_embed_texts(summaries)

        # Create EmbeddedChunk objects with summaries and encrypted text
        embedded_chunks = []
        for chunk, embedding, summary, encrypted_text in zip(chunks, embeddings, summaries, encrypted_texts):
            embedded_chunk = EmbeddedChunk(
                chunk=chunk,
                embedding=embedding,
                book_id=book_id,
                license_type=license_type,
                summary=summary,
                encrypted_text=encrypted_text
            )
            embedded_chunks.append(embedded_chunk)

        return embedded_chunks

    def _batch_embed_texts(self, texts: List[str]) -> List[List[float]]:
        """
        Batch embed texts using OpenAI API with automatic batching.

        Args:
            texts: List of text strings to embed

        Returns:
            List of embedding vectors (list of floats)
        """
        if not texts:
            return []

        # OpenAI allows up to 2048 inputs per request, but we'll be conservative
        batch_size = 100  # Safe batch size to avoid rate limits
        all_embeddings = []

        for i in range(0, len(texts), batch_size):
            batch_texts = texts[i:i + batch_size]

            try:
                response = self.client.embeddings.create(
                    input=batch_texts,
                    model=EMBEDDING_MODEL
                )

                # Extract embeddings from response
                batch_embeddings = [data.embedding for data in response.data]
                all_embeddings.extend(batch_embeddings)

                print(f"Embedded batch {i//batch_size + 1}/{(len(texts) + batch_size - 1)//batch_size} ({len(batch_texts)} texts)")

            except Exception as e:
                raise RuntimeError(f"Failed to embed batch starting at index {i}: {str(e)}")

        return all_embeddings

    def get_pinecone_vectors(self, embedded_chunks: List[EmbeddedChunk]) -> List[Dict[str, Any]]:
        """
        Convert EmbeddedChunk objects to Pinecone-ready vector format.

        Args:
            embedded_chunks: List of EmbeddedChunk objects

        Returns:
            List of dictionaries in Pinecone upsert format
        """
        return [chunk.to_pinecone_format() for chunk in embedded_chunks]

    def estimate_cost(self, total_tokens: int) -> float:
        """
        Estimate the cost of embedding based on token count.

        Args:
            total_tokens: Total number of tokens processed

        Returns:
            Estimated cost in USD
        """
        from .config import EMBEDDING_COST_PER_MILLION_TOKENS
        return (total_tokens / 1_000_000) * EMBEDDING_COST_PER_MILLION_TOKENS