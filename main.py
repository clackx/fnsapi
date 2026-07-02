import io
import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, File, UploadFile, HTTPException, Request
from fastapi.responses import HTMLResponse

from qr_extractor import extract_qr_codes
from fns_client import get_data
from db_logger import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield

app = FastAPI(title="QR Scanner API", lifespan=lifespan)

ALLOWED_EXTENSIONS = ['.pdf', '.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.tif', '.gif', '.webp', '.jfif']
INDEX_HTML = (Path(__file__).parent / "templates" / "index.html").read_text(encoding="utf-8")


@app.get("/", response_class=HTMLResponse)
async def upload_page():
    return HTMLResponse(content=INDEX_HTML)


@app.post("/upload/")
async def upload_file(file: UploadFile = File(...)):
    ext = os.path.splitext(file.filename)[1].lower() if file.filename else ''
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Неподдерживаемый формат: {ext}")

    print(f'загружен {file.filename}')
    result = extract_qr_codes(file)
    print('extract_qr_codes res:', result)
    if type(result) != dict:
        return result

    qr_data = result.get('tax_qr')
    if len(qr_data):
        qr_data = qr_data[0]
        print(f' !! распознан {qr_data}')
        result = get_data(qr_data, filename=file.filename)

    return result


@app.post("/upload-from-url/")
async def upload_from_url(request: Request):
    try:
        data = await request.json()
        file_url = data.get('file_url')
        if not file_url:
            raise HTTPException(status_code=400, detail="Нет параметра file_url")

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(file_url)
            resp.raise_for_status()
            content = resp.content

        filename = file_url.split('/')[-1] or "downloaded_file"
        fake_file = UploadFile(filename=filename, file=io.BytesIO(content))

        result = extract_qr_codes(fake_file)
        result['source_url'] = file_url
        return result

    except httpx.HTTPError as e:
        raise HTTPException(status_code=400, detail=f"Ошибка скачивания: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка: {str(e)}")


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8088, reload=True)
