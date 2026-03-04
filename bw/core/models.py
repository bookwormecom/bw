from typing import List, Optional
from dataclasses import dataclass
from uuid import uuid4

@dataclass
class Chunk:
    """Represents a chunk of text with metadata."""
    text: str
    chapter_id: int
    chunk_index: int
    token_count: int
    book_title: Optional[str] = None
    chapter_title: Optional[str] = None

@dataclass
class EmbeddedChunk:
    """Represents a chunk with its vector embedding and metadata."""
    chunk: Chunk
    embedding: List[float]
    book_id: str
    license_type: str
    summary: str = ""  # 1-sentence summary for hierarchical embedding
    encrypted_text: str = ""  # AES-encrypted raw text for zero-text storage

    def to_pinecone_format(self) -> dict:
        """Convert to the format expected by Pinecone/Qdrant upsert."""
        return {
            "id": f"{self.book_id}_ch{self.chunk.chapter_id}_chunk{self.chunk.chunk_index}",
            "values": self.embedding,
            "metadata": {
                "book_id": self.book_id,
                "book_title": self.chunk.book_title or "Unknown",
                "chapter_id": self.chunk.chapter_id,
                "chunk_index": self.chunk.chunk_index,
                "token_count": self.chunk.token_count,
                "license_type": self.license_type,
                "text_preview": self.chunk.text[:100] + "..." if len(self.chunk.text) > 100 else self.chunk.text,
                "chapter_title": self.chunk.chapter_title or f"Chapter {self.chunk.chapter_id}",
                "summary_tag": self.summary,  # For hierarchical RAG search
                "encrypted_text": self.encrypted_text  # Zero-text encrypted storage
            }
        }