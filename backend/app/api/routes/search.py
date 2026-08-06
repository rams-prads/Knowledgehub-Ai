from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.database import get_db
from app.schemas.search import SearchRequest
from app.services.retrieval_service import RetrievalService

router = APIRouter(
    prefix="/search",
    tags=["Search"]
)

retrieval_service = RetrievalService()


@router.post("")
def search(
    request: SearchRequest,
    db: Session = Depends(get_db),
):

    chunks = retrieval_service.retrieve_chunks(
        query=request.query,
        db=db,
        top_k=request.top_k,
        document_id=request.document_id,
        document_ids=request.document_ids,
    )

    return [
        {
            "document_id": chunk.document_id,
            "filename": (
                chunk.document.original_filename
                if chunk.document
                else chunk.document_id
            ),
            "chunk_index": chunk.chunk_index,
            "distance": float(distance),
            "similarity": round(1 - float(distance), 4),
            "section_title": chunk.section_title,
            "page_start": chunk.page_start,
            "page_end": chunk.page_end,
            "text": chunk.text,
        }
        for chunk, distance in chunks
    ]