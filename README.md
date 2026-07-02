# QR Scanner API

FastAPI-сервис для распознавания QR-кодов ФНС на сканах чеков (PDF/JPG/PNG/BMP/TIFF/GIF/WEBP) и получения данных чека через OpenAPI nalog.ru.

## Структура

- `main.py` — FastAPI-приложение и HTTP-эндпоинты (точка входа).
- `qr_extractor.py` — распознавание QR-кодов на изображениях и PDF.
- `fns_client.py` — клиент OpenAPI nalog.ru (получение данных чека по QR).
- `templates/index.html` — страница загрузки файла.

## Настройка

```bash
cp .env.example .env
# заполнить FNS_MASTER_TOKEN, при необходимости HTTP_PROXY/HTTPS_PROXY
pip install -r requirements.txt
```

## Запуск

```bash
python main.py
```

Сервис поднимется на `http://0.0.0.0:8088`.

### Docker

```bash
docker build -t qr-scanner-api \
  --build-arg HTTP_PROXY --build-arg HTTPS_PROXY --build-arg NO_PROXY .
docker run --env-file .env -p 8088:8088 qr-scanner-api
```

### Docker Compose

`docker-compose.yml` читает `.env` из текущей директории и пробрасывает
`HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` как build-args (нужны на этапе `apt-get`/`pip install`),
а также передаёт весь `.env` (включая `FNS_MASTER_TOKEN`) в контейнер как runtime-переменные.

```bash
docker compose up --build
```

## Эндпоинты

- `GET /` — страница загрузки файла.
- `POST /upload/` — загрузка файла через `multipart/form-data`.
- `POST /upload-from-url/` — загрузка файла по прямой ссылке (JSON `{"file_url": "..."}`).
