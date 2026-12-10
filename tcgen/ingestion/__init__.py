"""Text and PDF ingestion utilities."""

from tcgen.ingestion.document import ExtractionResult, extract_document
from tcgen.ingestion.loader import clean_text, load_document, split_requirements

__all__ = ["ExtractionResult", "clean_text", "extract_document", "load_document", "split_requirements"]
