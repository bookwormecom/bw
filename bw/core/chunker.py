import re
import tiktoken
from typing import List, Generator
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))
from models import Chunk
from config import CHUNK_SIZE_TOKENS, CHUNK_OVERLAP_TOKENS

def _compact_context(text: str) -> str:
    """
    Context Compactor (Librarian Logic)
    Removes "fluff" words and noise, leaving only the "Ground Truth".
    """
    if not text:
        return ""
    
    # Simple stop-word removal for aggressive compaction
    stop_words = r'\b(the|is|at|which|on|for|a|an|with|and|or|but|so|because|although|yet)\b'
    compacted = re.sub(stop_words, '', text, flags=re.IGNORECASE)
    
    # Clean up extra spaces left behind
    compacted = re.sub(r'\s{2,}', ' ', compacted).strip()
    return compacted

def _redact_secrets(text: str) -> tuple[str, dict]:
    """
    Secret-Blind Redaction
    Detects high-entropy strings and replaces them with handles.
    """
    secrets_cache = {}
    sanitized_text = text
    counter = 1

    # Simple regex for generic secrets
    patterns = [
        r'(sk-[a-zA-Z0-9]{20,})',        # OpenAI / generic keys
        r'(AKIA[0-9A-Z]{16})',           # AWS keys
        r'\b([a-zA-Z0-9]{32,})\b'        # Generic hashes/tokens
    ]

    for pattern in patterns:
        def replace_match(match):
            nonlocal counter
            val = match.group(1)
            # Basic check to skip regular long words
            if val.isalpha() and val.islower():
                return val
                
            handle = f"[[SECRET_KEY_{counter:02d}]]"
            secrets_cache[handle] = val
            counter += 1
            return handle
            
        sanitized_text = re.sub(pattern, replace_match, sanitized_text)

    return sanitized_text, secrets_cache

def chunk_text_by_chapters(chapters: List[tuple], book_title: str = None) -> Generator[Chunk, None, None]:
    """
    Chunk text from multiple chapters into smaller pieces suitable for embedding.
    Uses generator to minimize RAM usage and enable immediate processing.

    Args:
        chapters: List of (chapter_title, chapter_text) tuples
        book_title: Title of the book for metadata

    Yields:
        Chunk objects one by one
    """
    global_chunk_index = 0

    for chapter_id, (chapter_title, chapter_text) in enumerate(chapters):
        # Yield chunks from this chapter one by one
        for chunk in _chunk_single_chapter(
            chapter_text,
            chapter_id + 1,  # 1-based chapter numbering
            chapter_title,
            book_title,
            global_chunk_index
        ):
            yield chunk
            global_chunk_index += 1

def _chunk_single_chapter(chapter_text: str, chapter_id: int, chapter_title: str,
                         book_title: str, start_chunk_index: int) -> Generator[Chunk, None, None]:
    """
    Chunk a single chapter's text into smaller pieces.
    """
    # Split text into sentences for boundary-aware chunking
    sentences = _split_into_sentences(chapter_text)

    if not sentences:
        return []

    # Initialize token encoder
    encoder = tiktoken.get_encoding("cl100k_base")  # Used by text-embedding-3-small

    current_chunk_sentences = []
    current_token_count = 0
    chunk_index = start_chunk_index

    i = 0
    while i < len(sentences):
        sentence = sentences[i]
        sentence_tokens = len(encoder.encode(sentence))

        # Check if adding this sentence would exceed chunk size
        if current_token_count + sentence_tokens > CHUNK_SIZE_TOKENS and current_chunk_sentences:
            # Create chunk from current sentences
            chunk_text = " ".join(current_chunk_sentences)
            
            # Apply Context Compactor & Entropy Scanner
            compacted_text = _compact_context(chunk_text)
            sanitized_text, secrets = _redact_secrets(compacted_text)
            
            # NOTE: In production, `secrets` dictionary would be sent to Volatile RAM (Redis)
            # with a 48h TTL mapping the handles to the actual values.
            # For the local prototype, we embed the sanitized text.
            
            chunk_token_count = len(encoder.encode(sanitized_text))

            yield Chunk(
                text=sanitized_text,
                chapter_id=chapter_id,
                chunk_index=chunk_index,
                token_count=chunk_token_count,
                book_title=book_title,
                chapter_title=chapter_title
            )
            chunk_index += 1

            # Start new chunk with overlap from previous chunk
            overlap_sentences = _get_overlap_sentences(current_chunk_sentences, CHUNK_OVERLAP_TOKENS, encoder)
            current_chunk_sentences = overlap_sentences
            current_token_count = sum(len(encoder.encode(s)) for s in overlap_sentences)

            # Reset i to continue from where we left off, but account for overlap
            overlap_token_count = sum(len(encoder.encode(s)) for s in overlap_sentences)
            if overlap_token_count >= CHUNK_OVERLAP_TOKENS:
                # We've captured enough overlap, continue with current sentence
                pass
            else:
                # Need more sentences for overlap, continue building
                continue
        else:
            # Add sentence to current chunk
            current_chunk_sentences.append(sentence)
            current_token_count += sentence_tokens
            i += 1

    # Don't forget the last chunk
    if current_chunk_sentences:
        chunk_text = " ".join(current_chunk_sentences)
        
        # Apply Context Compactor & Entropy Scanner
        compacted_text = _compact_context(chunk_text)
        sanitized_text, secrets = _redact_secrets(compacted_text)
        
        chunk_token_count = len(encoder.encode(sanitized_text))

        yield Chunk(
            text=sanitized_text,
            chapter_id=chapter_id,
            chunk_index=chunk_index,
            token_count=chunk_token_count,
            book_title=book_title,
            chapter_title=chapter_title
        )

def _split_into_sentences(text: str) -> List[str]:
    """
    Split text into sentences using regex patterns.
    This is a simplified sentence splitter - for production, consider using NLTK or spaCy.
    """
    # Basic sentence splitting regex
    sentence_endings = r'(?<=[.!?])\s+'

    # Split on sentence endings
    sentences = re.split(sentence_endings, text.strip())

    # Filter out empty sentences and clean up
    sentences = [s.strip() for s in sentences if s.strip()]

    # Handle abbreviations and titles (basic approach)
    # This is not perfect but better than nothing
    reconstructed_sentences = []
    current_sentence = ""

    for sentence in sentences:
        current_sentence += sentence + " "

        # If sentence ends with proper punctuation and isn't an abbreviation
        if re.search(r'[.!?]$', sentence):
            # Check if it might be an abbreviation (single letter + period)
            if not re.search(r'\b[A-Za-z]\.$', sentence):
                reconstructed_sentences.append(current_sentence.strip())
                current_sentence = ""

    # Add any remaining content as the last sentence
    if current_sentence.strip():
        reconstructed_sentences.append(current_sentence.strip())

    return reconstructed_sentences if reconstructed_sentences else [text.strip()]

def _get_overlap_sentences(sentences: List[str], target_overlap_tokens: int, encoder) -> List[str]:
    """
    Get sentences from the end of the chunk to create overlap for the next chunk.
    """
    overlap_sentences = []
    overlap_tokens = 0

    # Work backwards through sentences to get target overlap
    for sentence in reversed(sentences):
        sentence_tokens = len(encoder.encode(sentence))
        if overlap_tokens + sentence_tokens <= target_overlap_tokens:
            overlap_sentences.insert(0, sentence)  # Insert at beginning to maintain order
            overlap_tokens += sentence_tokens
        else:
            break

    return overlap_sentences