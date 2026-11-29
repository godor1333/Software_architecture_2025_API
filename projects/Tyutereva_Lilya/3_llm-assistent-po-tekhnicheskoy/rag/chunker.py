import re
from typing import List, Tuple
from models import DocumentChunk, TechDocumentInput


class HeadingAwareChunker:
    """Разбивает техническую документацию (Markdown) на чанки с сохранением заголовка раздела и перекрытием."""

    def __init__(self, chunk_size_words: int = 90, overlap_words: int = 20) -> None:
        self.chunk_size = max(25, chunk_size_words)
        self.overlap = min(overlap_words, self.chunk_size // 2)

    def _split_sections(self, content: str) -> List[Tuple[str, str]]:
        sections: List[Tuple[str, str]] = []
        current_heading = "Общее описание"
        buffer: List[str] = []

        for line in content.splitlines():
            m = re.match(r"^(#{1,3})\s+(.+)$", line.strip())
            if m:
                if buffer and "\n".join(buffer).strip():
                    sections.append((current_heading, "\n".join(buffer).strip()))
                    buffer = []
                current_heading = m.group(2).strip()
            else:
                buffer.append(line)

        if buffer and "\n".join(buffer).strip():
            sections.append((current_heading, "\n".join(buffer).strip()))
        return sections or [(current_heading, content.strip())]

    def chunk_document(self, doc: TechDocumentInput) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        idx = 0
        for section_title, sec_text in self._split_sections(doc.content):
            words = sec_text.split()
            if not words:
                continue
            step = max(1, self.chunk_size - self.overlap)
            start = 0
            while start < len(words):
                window = words[start : start + self.chunk_size]
                chunk_text = f"[{section_title}] " + " ".join(window)
                chunks.append(
                    DocumentChunk(
                        doc_id=doc.doc_id,
                        doc_title=doc.title,
                        service_name=doc.service_name,
                        version=doc.version,
                        section_title=section_title,
                        chunk_index=idx,
                        text=chunk_text,
                    )
                )
                idx += 1
                if start + self.chunk_size >= len(words):
                    break
                start += step
        return chunks
