"""
FastAPI mínimo para rodar localmente.

Endpoints:
- GET /health    -> {"ok": true}
- POST /ingest   -> recebe imagem (multipart/form-data) e retorna metadata.
                   Integre aqui sua lógica do receipt-agent (process_image).
"""

import os
import tempfile
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.responses import JSONResponse
from dotenv import load_dotenv

# Carrega variáveis do .env (se existir)
load_dotenv()

app = FastAPI(title="receipt-agent-min", version="0.1.0")

@app.get("/health")
def health():
    return {"ok": True}

@app.post("/ingest")
async def ingest(file: UploadFile = File(...), note: str | None = Form(None)):
    # Salva o upload temporariamente (ex.: para enviar ao agente depois)
    suffix = os.path.splitext(file.filename or "")[-1] or ".bin"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        content = await file.read()
        tmp.write(content)
        tmp_path = tmp.name

    # Aqui você chamaria o seu agente, ex.:
    # from src.agent import process_image
    # result = process_image(tmp_path, model=os.getenv("OPENAI_MODEL", "gpt-4o"))

    # Por enquanto, respondemos com metadados básicos
    resp = {
        "ok": True,
        "filename": file.filename,
        "content_type": file.content_type,
        "size_bytes": len(content),
        "tmp_path": tmp_path,
        "note": note,
        "message": "Subiu com sucesso. Integre aqui a chamada do receipt-agent."
    }
    return JSONResponse(resp)
