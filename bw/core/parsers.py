from typing import List, Tuple, Optional
import os
import re
import sys
import tempfile
sys.path.insert(0, os.path.dirname(__file__))
from config import SUPPORTED_EXTENSIONS

try:
    from unstructured.partition.auto import partition
    from unstructured.documents.elements import Element, Title, NarrativeText
    UNSTRUCTURED_AVAILABLE = True
except ImportError:
    UNSTRUCTURED_AVAILABLE = False

def extract_text_from_file(file_path: str) -> List[Tuple[str, str]]:
    """
    Extract text from a file and group by chapter boundaries using Unstructured-IO.

    Args:
        file_path: Path to the file (PDF, EPUB, DOCX, or TXT)

    Returns:
        List of (chapter_title, text) tuples, where text is the full chapter content
    """
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"File not found: {file_path}")

    # Check file extension
    _, ext = os.path.splitext(file_path.lower())
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file type: {ext}. Supported: {SUPPORTED_EXTENSIONS}")

    try:
        if ext == '.pdf':
            return _parse_pdf_with_pymupdf(file_path)
        if UNSTRUCTURED_AVAILABLE:
            # Use Unstructured-IO for EPUB, DOCX
            return _parse_with_unstructured(file_path)
        else:
            # Fallback to simple text parsing
            if ext == '.txt':
                return _parse_text_file(file_path)
            else:
                raise NotImplementedError(f"Unstructured-IO not available. Only .txt files supported.")

    except Exception as e:
        raise RuntimeError(f"Failed to extract text from {file_path}: {str(e)}")


def _parse_pdf_with_pymupdf(file_path: str) -> List[Tuple[str, str]]:
    """
    Parse PDF using PyMuPDF: TOC bookmarks first, then pymupdf4llm heading detection.
    Falls back to Unstructured-IO if PyMuPDF fails (e.g., image-only PDFs).
    """
    try:
        import pymupdf
    except ImportError:
        if UNSTRUCTURED_AVAILABLE:
            print("PyMuPDF not available, falling back to Unstructured-IO for PDF...")
            return _parse_with_unstructured(file_path)
        raise RuntimeError("PyMuPDF not installed. Install with: pip install pymupdf")

    doc = pymupdf.open(file_path)
    try:
        toc = doc.get_toc()
        if toc:
            chapters = _parse_pdf_toc(doc, toc)
            if chapters:
                print(f"Extracted {len(chapters)} chapters from PDF TOC bookmarks")
                return chapters

        # Tier 2: pymupdf4llm markdown with heading detection
        try:
            import pymupdf4llm
            md = pymupdf4llm.to_markdown(file_path)
            chapters = _parse_pdf_markdown_headers(md)
            if chapters:
                print(f"Extracted {len(chapters)} chapters from PDF heading detection")
                return chapters
            # No headers found - treat whole doc as one chapter
            if md.strip():
                return [("Full Text", md.strip())]
        except ImportError:
            pass
        except Exception as e:
            print(f"pymupdf4llm failed: {e}")

        # Fallback to Unstructured-IO (handles OCR, complex layouts)
        if UNSTRUCTURED_AVAILABLE:
            print("Falling back to Unstructured-IO for PDF...")
            return _parse_with_unstructured(file_path)

        # Last resort: extract raw text with PyMuPDF
        all_text = []
        for i in range(len(doc)):
            page = doc.load_page(i)
            all_text.append(page.get_text("text"))
        full_text = "\n\n".join(all_text).strip()
        if full_text:
            return [("Full Text", full_text)]
        raise RuntimeError("No text could be extracted from PDF")
    finally:
        doc.close()


def _parse_pdf_toc(doc, toc: List) -> List[Tuple[str, str]]:
    """
    Extract chapters from PDF TOC bookmarks. Uses top-level (level 1) entries.
    get_toc() returns [[level, title, page], ...] with 1-based page numbers.
    """
    # Filter to top-level entries (level 1) and sort by page
    top_level = [(level, title.strip(), page) for level, title, page in toc if level == 1 and title.strip()]
    if not top_level:
        return []

    top_level.sort(key=lambda x: x[2])
    num_pages = len(doc)
    chapters = []

    for i, (_, title, page_start) in enumerate(top_level):
        page_idx_start = max(0, page_start - 1)  # 1-based to 0-based
        if i + 1 < len(top_level):
            page_idx_end = top_level[i + 1][2] - 1  # End before next chapter
        else:
            page_idx_end = num_pages - 1

        page_idx_end = min(page_idx_end, num_pages - 1)
        if page_idx_start > page_idx_end:
            continue

        parts = []
        for p in range(page_idx_start, page_idx_end + 1):
            page = doc.load_page(p)
            parts.append(page.get_text("text"))
        chapter_text = "\n\n".join(parts).strip()
        if chapter_text:
            chapters.append((title, chapter_text))

    return chapters


def _is_valid_chapter_title(title: str) -> bool:
    """
    Filter out garbage headings: sentence fragments, pull quotes, corrupted text.
    """
    t = title.strip()
    if len(t) < 3 or len(t) > 80:
        return False
    # Reject if starts with lowercase (sentence fragment)
    if t[0].islower():
        return False
    # Reject backticks, pipe (common in corrupted PDF output)
    if '`' in t or '|' in t:
        return False
    # Reject mixed-case gibberish (e.g. "ScReeNWni" from font encoding)
    caps = sum(1 for c in t if c.isupper())
    if 3 < len(t) < 16 and 0.25 < caps / len(t) < 0.75:
        return False
    # Reject if >40% non-alphanumeric (excluding spaces, hyphens, apostrophes)
    alpha = sum(1 for c in t if c.isalnum() or c in " -'")
    if alpha / max(len(t), 1) < 0.6:
        return False
    # Reject sentence fragments: ends with comma, or "word." (single word + period)
    if t.endswith(',') or (t.endswith('.') and len(t.split()) <= 2):
        return False
    return True


def _parse_pdf_markdown_headers(md: str) -> List[Tuple[str, str]]:
    """
    Split markdown (from pymupdf4llm) on # / ## / ### headers into chapters.
    Filters out garbage headings (sentence fragments, pull quotes, corrupted text).
    """
    header_pattern = re.compile(r'^(#{1,3})\s+(.+)$', re.MULTILINE)
    chapters = []
    current_title = "Introduction"
    current_lines = []

    for line in md.split('\n'):
        match = header_pattern.match(line)
        if match:
            candidate = match.group(2).strip()
            if _is_valid_chapter_title(candidate):
                if current_lines:
                    chapter_text = '\n'.join(current_lines).strip()
                    if chapter_text:
                        chapters.append((current_title, chapter_text))
                    current_lines = []
                current_title = candidate
            else:
                # Treat invalid "header" as body text
                current_lines.append(line)
        else:
            current_lines.append(line)

    if current_lines:
        chapter_text = '\n'.join(current_lines).strip()
        if chapter_text:
            chapters.append((current_title, chapter_text))

    return chapters


def _parse_with_unstructured(file_path: str) -> List[Tuple[str, str]]:
    """
    Parse file using Unstructured-IO and group by chapter boundaries.
    Uses secure temporary directory to prevent temp file leaks.

    Args:
        file_path: Path to the file

    Returns:
        List of (chapter_title, chapter_text) tuples
    """
    print(f"Using Unstructured-IO to parse {file_path}...")

    # SECURITY: Use controlled temporary directory to prevent temp file leaks
    with tempfile.TemporaryDirectory(prefix="bookworme_secure_") as temp_dir:
        # Force Unstructured-IO to use our secure temp directory
        original_temp = os.environ.get('TMPDIR', os.environ.get('TEMP', os.environ.get('TMP', '/tmp')))
        os.environ['TMPDIR'] = temp_dir
        os.environ['TEMP'] = temp_dir
        os.environ['TMP'] = temp_dir

        try:
            # For PDFs, try different strategies
            if file_path.lower().endswith('.pdf'):
                try:
                    from unstructured.partition.pdf import partition_pdf
                    print("Trying PDF text extraction (fast strategy)...")

                    # First try fast strategy for text-based PDFs
                    try:
                        elements = partition_pdf(file_path, strategy="fast")
                        print(f"Fast strategy extracted {len(elements)} elements")
                    except Exception as e:
                        print(f"Fast strategy failed: {e}")
                        print("Trying auto strategy...")
                        elements = partition(file_path)
                        print(f"Auto strategy extracted {len(elements)} elements")

                except ImportError:
                    print("PDF-specific partition not available, using auto partition...")
                    elements = partition(file_path)
                    print(f"Auto partition extracted {len(elements)} elements")
            else:
                elements = partition(file_path)
                print(f"Extracted {len(elements)} elements")

            # Check if we got meaningful content
            total_text_length = sum(len(elem.text) for elem in elements if hasattr(elem, 'text'))
            print(f"Total text length: {total_text_length} characters")

            if total_text_length < 100:
                print("\n" + "="*60)
                print("WARNING: Very little text extracted!")
                print("This PDF may contain mostly images/scanned pages.")
                print("To process image-based PDFs, you have several options:")
                print("1. Convert to text PDF: Use online tools like ILovePDF, SmallPDF")
                print("2. Install Tesseract OCR: Download from https://github.com/UB-Mannheim/tesseract/wiki")
                print("3. Use cloud OCR services (requires API keys)")
                print("="*60 + "\n")

            # Group elements by chapter boundaries
            chapters = _group_elements_by_chapters(elements)

            return chapters

        finally:
            # SECURITY: Restore original temp directory environment
            if 'TMPDIR' in os.environ:
                os.environ['TMPDIR'] = original_temp
            if 'TEMP' in os.environ:
                os.environ['TEMP'] = original_temp
            if 'TMP' in os.environ:
                os.environ['TMP'] = original_temp

            # The TemporaryDirectory context manager automatically cleans up all temp files

def _group_elements_by_chapters(elements: List[Element]) -> List[Tuple[str, str]]:
    """
    Group document elements into chapters by detecting standard chapter heading patterns.
    Looks for: "Chapter X", "Part X", "Section X", etc. with context validation.

    Args:
        elements: List of unstructured elements from partition()

    Returns:
        List of (chapter_title, chapter_text) tuples
    """
    import re

    # Chapter heading patterns (case-insensitive)
    chapter_patterns = [
        r'^chapter\s+\d+',           # Chapter 1, Chapter 2, etc.
        r'^chapter\s+[IVXLCDM]+',    # Chapter I, Chapter II, etc.
        r'^chapter\s+(one|two|three|four|five|six|seven|eight|nine|ten)',  # Chapter One, etc.
        r'^part\s+\d+',              # Part 1, Part 2, etc.
        r'^part\s+[IVXLCDM]+',       # Part I, Part II, etc.
        r'^section\s+\d+',           # Section 1, Section 2, etc.
        r'^section\s+[IVXLCDM]+',    # Section I, Section II, etc.
    ]

    compiled_patterns = [re.compile(pattern, re.IGNORECASE) for pattern in chapter_patterns]

    chapters = []
    current_title = "Introduction"
    current_text = []

    for element in elements:
        if hasattr(element, 'text') and element.text.strip():
            text = element.text.strip()

            # Check if this text matches a chapter heading pattern
            is_chapter_heading = False
            for pattern in compiled_patterns:
                if pattern.match(text):
                    # Additional context check: avoid false positives
                    # Make sure it's not in the middle of a long sentence
                    if len(text.split()) <= 10:  # Reasonable chapter title length
                        is_chapter_heading = True
                        break

            if is_chapter_heading:
                # Save the previous chapter if it has content
                if current_text:
                    chapter_text = "\n\n".join(current_text).strip()
                    if chapter_text:
                        chapters.append((current_title, chapter_text))
                    current_text = []

                # Start new chapter with this title
                current_title = text
            else:
                # Add text to current chapter
                current_text.append(text)

    # Don't forget the last chapter
    if current_text:
        chapter_text = "\n\n".join(current_text).strip()
        if chapter_text:
            chapters.append((current_title, chapter_text))

    # Fallback for books without standard chapter headings
    if not chapters and elements:
        all_text = "\n\n".join([elem.text for elem in elements if hasattr(elem, 'text') and elem.text.strip()])
        if all_text.strip():
            chapters.append(("Full Text", all_text.strip()))

    return chapters

def _parse_text_file(file_path: str) -> List[Tuple[str, str]]:
    """
    Parse a text file and split into chapters based on markdown-style headers.

    Args:
        file_path: Path to the text file

    Returns:
        List of (chapter_title, chapter_text) tuples
    """
    with open(file_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Split by markdown headers (lines starting with #)
    chapters = []
    lines = content.split('\n')
    current_chapter_title = "Introduction"
    current_chapter_lines = []

    for line in lines:
        line = line.strip()
        if line.startswith('#'):
            # Save previous chapter if it has content
            if current_chapter_lines:
                chapter_text = '\n'.join(current_chapter_lines).strip()
                if chapter_text:
                    chapters.append((current_chapter_title, chapter_text))
                current_chapter_lines = []

            # Start new chapter
            current_chapter_title = line.lstrip('#').strip()
        else:
            if line:  # Skip empty lines
                current_chapter_lines.append(line)

    # Don't forget the last chapter
    if current_chapter_lines:
        chapter_text = '\n'.join(current_chapter_lines).strip()
        if chapter_text:
            chapters.append((current_chapter_title, chapter_text))

    # If no chapters found, treat whole file as one chapter
    if not chapters and content.strip():
        chapters.append(("Full Text", content.strip()))

    return chapters