# QR Scanner API

FastAPI-сервис для распознавания QR-кодов ФНС на сканах чеков (PDF/JPG/PNG/BMP/TIFF/GIF/WEBP) и получения данных чека через OpenAPI nalog.ru.

## Структура

- `main.py` — FastAPI-приложение и HTTP-эндпоинты (точка входа).
- `qr_extractor.py` — распознавание QR-кодов на изображениях и PDF.
- `fns_client.py` — клиент OpenAPI nalog.ru (получение данных чека по QR).
- `db_logger.py` — журнал запросов к ФНС в Postgres (см. ниже).
- `templates/index.html` — страница загрузки файла.
- `models/qrdet-m.pt` — веса модели детекции QR (см. ниже).

## Настройка

```bash
cp .env.example .env
# заполнить FNS_MASTER_TOKEN, при необходимости HTTP_PROXY/HTTPS_PROXY
pip install -r requirements.txt

# если нет доступа к github.com — положить веса qrdet из репозитория вручную
# (для Docker это делает entrypoint-скрипт автоматически)
QRDET_DIR="$(python -c 'import qrdet, os; print(os.path.dirname(qrdet.__file__))')/.model"
mkdir -p "$QRDET_DIR"
cp models/qrdet-m.pt "$QRDET_DIR/qrdet-m.pt"
printf '%s' 'https://github.com/Eric-Canas/qrdet/releases/download/v2.0_release' > "$QRDET_DIR/current_release.txt"
```

## Запуск

```bash
python main.py
```

Сервис поднимется на `http://0.0.0.0:8088`.

### Docker

Зависимости (torch/ultralytics/cuda и т.д., суммарно ~8ГБ) не запекаются в образ —
они ставятся при **первом старте контейнера** в `./venv` на хосте (bind-mount в
`/opt/venv`), и переиспользуются при последующих запусках и пересборках образа.
Образ сам по себе, без примонтированной `./venv`, не самодостаточен — это
осознанный компромисс ради лёгкого образа и отсутствия повторной установки
пакетов при каждой пересборке. Если `requirements.txt` меняется, зависимости
переустановятся автоматически (сверяется хэш файла).

```bash
docker build -t qr-scanner-api --build-arg HTTP_PROXY --build-arg NO_PROXY .
docker run --env-file .env -p 8088:8088 -v "$(pwd)/venv:/opt/venv" qr-scanner-api
```

Первый запуск займёт время (скачивание и установка зависимостей), последующие — секунды.

Библиотека `qrdet` при первом использовании обычно сама скачивает веса модели
(`qrdet-m.pt`, ~52МБ) с GitHub Releases — если у хоста нет доступа к нему, это
упадёт. Поэтому файл лежит в репозитории (`models/qrdet-m.pt`), и entrypoint-скрипт
после установки зависимостей сам кладёт его в `site-packages/qrdet/.model/` вместе
со служебной меткой, по которой `qrdet` считает веса уже загруженными и не
пытается обращаться в сеть.

### Docker Compose

`docker-compose.yml` читает `.env` из текущей директории, пробрасывает `HTTP_PROXY`/`NO_PROXY`
как build-args, весь `.env` (включая `FNS_MASTER_TOKEN`) — как runtime-переменные контейнера,
и монтирует `./venv` в `/opt/venv` для описанной выше схемы установки зависимостей.

```bash
docker compose up --build
```

## Эндпоинты

- `GET /` — страница загрузки файла.
- `POST /upload/` — загрузка файла через `multipart/form-data`.
- `POST /upload-from-url/` — загрузка файла по прямой ссылке (JSON `{"file_url": "..."}`).

## Журнал запросов к ФНС (Postgres)

Каждый вызов `/upload/`, дошедший до распознанного налогового QR, логируется в
таблицу `receipt_requests_log` (создаётся автоматически при старте приложения):
дата запроса (`requested_at`), имя файла, распознанный текст QR (`qr_text`) и
собранный SOAP-запрос к ФНС (`business_xml`, `NULL` если QR не прошёл локальную
валидацию — тогда до `business_xml` дело не доходит). Нужен для разбора, из-за
каких именно параметров ФНС отклоняет чек.

Задаётся через `DATABASE_URL` в `.env`. Если переменная не задана или БД
недоступна — логирование просто отключается, на работу самого сервиса это не
влияет.

- Локальный запуск (`python main.py`): `DATABASE_URL=postgresql://user:pass@localhost:5432/db`.
- Через `docker compose`/Docker: используйте `host.docker.internal` вместо
  `localhost`, если Postgres не в том же compose-стеке — изнутри контейнера
  `localhost` означает сам контейнер, а не хост. `docker-compose.yml` уже
  прокидывает `host.docker.internal` в контейнер (`extra_hosts`).
