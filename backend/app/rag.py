import io, math
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import select
from .ai import embed
from .models import Chunk, Document

def chunk_text(t: str, size=800, overlap=100):
    return [t[i:i + size] for i in range(0, len(t), size - overlap) if t[i:i + size].strip()]

def extract_pdf_text(data: bytes) -> str:
    try:
        return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
    except (PdfReadError, ValueError) as error:
        raise ValueError("Invalid PDF file") from error


def prepare_pdf_document(db, name: str, text: str):
    parts = chunk_text(text)
    doc = Document(name=name)
    db.add(doc)
    db.flush()
    for t, e in zip(parts, embed(parts) if parts else []):
        db.add(Chunk(document_id=doc.id, text=t, embedding=e))
    return doc, len(parts)


def ingest_pdf(db, name: str, data: bytes) -> int:
    _, chunks = prepare_pdf_document(db, name, extract_pdf_text(data))
    db.commit()
    return chunks

def search(db, query: str, k=3) -> list[str]:
    q = embed([query])[0]
    def cos(a, b): return sum(x * y for x, y in zip(a, b)) / ((math.sqrt(sum(x*x for x in a)) * math.sqrt(sum(y*y for y in b))) or 1)
    rows = db.scalars(select(Chunk)).all()
    rows = [r for r in rows if len(r.embedding) == len(q)]
    return [r.text for r in sorted(rows, key=lambda r: -cos(q, r.embedding))[:k]]
