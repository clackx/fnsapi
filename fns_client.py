"""Client for the FNS (nalog.ru) OpenAPI: resolves a receipt QR payload into ticket data."""
import os
import time
import json
import xml.etree.ElementTree as ET
from datetime import datetime as dt
from decimal import Decimal, InvalidOperation

import requests
from dotenv import load_dotenv

from db_logger import log_receipt_request

load_dotenv()

MASTER_TOKEN = os.getenv("FNS_MASTER_TOKEN")
AUTH_URL = "https://openapi.nalog.ru:8090/open-api/AuthService/0.1"
BUSINESS_SERVICE_URL = "https://openapi.nalog.ru:8090/open-api/ais3/KktService/0.1"

# Outbound proxy, only needed if this service can't reach nalog.ru directly.
PROXIES = {}
if os.getenv("FNS_PROXY"):
    PROXIES["http"] = os.getenv("FNS_PROXY")
if os.getenv("FNS_PROXY"):
    PROXIES["https"] = os.getenv("FNS_PROXY")


def get_auth():
    if not MASTER_TOKEN:
        raise RuntimeError("FNS_MASTER_TOKEN is not set (see .env.example)")

    soap_request = f'''<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
    xmlns:ns="urn://x-artefacts-gnivc-ru/inplat/servin/OpenApiMessageConsumerService/types/1.0">
    <soapenv:Header/>
    <soapenv:Body>
        <ns:GetMessageRequest>
            <ns:Message>
                <tns:AuthRequest xmlns:tns="urn://x-artefacts-gnivc-ru/ais3/kkt/AuthService/types/1.0">
                <tns:AuthAppInfo>
                    <tns:MasterToken>{MASTER_TOKEN}</tns:MasterToken>
                </tns:AuthAppInfo>
                </tns:AuthRequest>
            </ns:Message>
        </ns:GetMessageRequest>
    </soapenv:Body>
    </soapenv:Envelope>'''

    headers = {
        "Content-Type": "text/xml; charset=UTF-8",
        "SOAPAction": "urn:GetMessageRequest",
        "Accept-Encoding": "gzip,deflate",
    }

    try:
        response = requests.post(
            AUTH_URL,
            data=soap_request.encode('utf-8'),
            headers=headers,
            proxies=PROXIES or None,
            verify=False,
            timeout=30
        )

        print(f"Статус ответа: {response.status_code}")
        print(f"Ответ:\n{response.text}")

        if response.status_code == 200:
            root = ET.fromstring(response.content)

            namespaces = {
                'soap': 'http://schemas.xmlsoap.org/soap/envelope/',
                'ns': 'urn://x-artefacts-gnivc-ru/inplat/servin/OpenApiMessageConsumerService/types/1.0',
                'tns': 'urn://x-artefacts-gnivc-ru/ais3/kkt/AuthService/types/1.0'
            }

            token = root.find('.//tns:Token', namespaces)
            expire_time = root.find('.//tns:ExpireTime', namespaces)

            if token is not None:
                print(f"\n✅ Временный токен: {token.text}")
                print(f"⏰ Истекает: {expire_time.text if expire_time is not None else 'неизвестно'}")
                return token.text
            else:
                print("\n❌ Не удалось извлечь токен из ответа")

    except requests.exceptions.RequestException as e:
        print(f"Ошибка при отправке запроса: {e}")


# 't' is normally "YYYYMMDDTHHMM", but cash registers on FFD 1.2 may emit
# ISO-8601 seconds too ("YYYYMMDDTHHMMSS"). The format must be picked by the
# length of the time part, not by trying both formats with strptime: %M/%S
# accept 1-2 digits, so trying "...%H%M%S" against a no-seconds value doesn't
# raise - it silently misreads the minutes as hours/minutes/seconds instead.
_DATE_FORMATS_BY_TIME_LEN = {4: "%Y%m%dT%H%M", 6: "%Y%m%dT%H%M%S"}
_REQUIRED_QR_FIELDS = ("t", "s", "fn", "i", "fp")


def _parse_receipt_qr(qr_data: str) -> dict:
    """Parses and validates a receipt QR payload into the fields GetTicketInfo needs.

    Raises ValueError with a human-readable reason if a required field is
    missing/malformed, instead of silently sending a wrong value to FNS.
    """
    try:
        params = dict(item.split('=', 1) for item in qr_data.split('&'))
    except ValueError:
        raise ValueError(f"Не удалось разобрать параметры QR: {qr_data!r}")

    missing = [f for f in _REQUIRED_QR_FIELDS if not params.get(f)]
    if missing:
        raise ValueError(f"В QR отсутствуют обязательные параметры: {', '.join(missing)}")

    try:
        sum_kopecks = int((Decimal(params['s']) * 100).to_integral_value())
    except (InvalidOperation, TypeError):
        raise ValueError(f"Некорректная сумма в QR: {params['s']!r}")

    _, sep, time_part = params['t'].partition('T')
    fmt = _DATE_FORMATS_BY_TIME_LEN.get(len(time_part)) if sep else None
    if fmt is None:
        raise ValueError(f"Не удалось распознать дату в QR: {params['t']!r}")
    try:
        dttm = dt.strptime(params['t'], fmt)
    except ValueError:
        raise ValueError(f"Не удалось распознать дату в QR: {params['t']!r}")

    return {
        'sum_kopecks': sum_kopecks,
        'date_formatted': dttm.strftime("%Y-%m-%dT%H:%M:%S"),
        'fn': params['fn'],
        'n': params.get('n', '1'),
        'i': params['i'],
        'fp': params['fp'],
    }


def get_answer(qr_data, filename=None):
    """Получение данных чека по QR-коду"""
    try:
        receipt = _parse_receipt_qr(qr_data)
    except ValueError as e:
        log_receipt_request(qr_text=qr_data, business_xml=None, filename=filename)
        return {'error': str(e)}

    access_token = get_auth()

    business_xml = f'''
        <tns:GetTicketRequest xmlns:tns="urn://x-artefacts-gnivc-ru/ais3/kkt/KktTicketService/types/1.0">
            <tns:GetTicketInfo>
                <tns:Sum>{receipt['sum_kopecks']}</tns:Sum>
                <tns:Date>{receipt['date_formatted']}</tns:Date>
                <tns:Fn>{receipt['fn']}</tns:Fn>
                <tns:TypeOperation>{receipt['n']}</tns:TypeOperation>
                <tns:FiscalDocumentId>{receipt['i']}</tns:FiscalDocumentId>
                <tns:FiscalSign>{receipt['fp']}</tns:FiscalSign>
                <tns:RawData>true</tns:RawData>
            </tns:GetTicketInfo>
        </tns:GetTicketRequest>'''

    log_receipt_request(qr_text=qr_data, business_xml=business_xml, filename=filename)

    soap_body = f"""
    <soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
        xmlns:ns="urn://x-artefacts-gnivc-ru/inplat/servin/OpenApiAsyncMessageConsumerService/types/1.0">
    <soapenv:Header/>
        <soapenv:Body>
            <ns:SendMessageRequest>
                <ns:Message>
                    {business_xml}
                </ns:Message>
            </ns:SendMessageRequest>
        </soapenv:Body>
    </soapenv:Envelope>
    """

    headers = {
        "Content-Type": "text/xml;charset=UTF-8",
        "SOAPAction": "urn:SendMessageRequest",
        "FNS-OpenApi-Token": access_token  # КРИТИЧЕСКИ ВАЖНО
    }

    print("Отправка бизнес-запроса...")
    try:
        response = requests.post(
            BUSINESS_SERVICE_URL,
            data=soap_body,
            headers=headers,
            proxies=PROXIES or None,
            verify=False
        )
    except Exception as err:
        return {'error': f"Ошибка отправки: {err}"}

    if response.status_code != 200:
        return {'error': f"Ошибка отправки: {response.status_code}" + response.text}

    root = ET.fromstring(response.text)
    message_id = root.find(".//{urn://x-artefacts-gnivc-ru/inplat/servin/OpenApiAsyncMessageConsumerService/types/1.0}MessageId")
    if message_id is None:
        return {'error': "Не удалось найти MessageId в ответе \n" + response.text}

    message_id = message_id.text
    print(f"Запрос принят. MessageId: {message_id}")

    print("Начало опроса статуса...")
    get_message_body = f"""
    <soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
                    xmlns:ns="urn://x-artefacts-gnivc-ru/inplat/servin/OpenApiAsyncMessageConsumerService/types/1.0">
    <soapenv:Header/>
    <soapenv:Body>
        <ns:GetMessageRequest>
            <ns:MessageId>{message_id}</ns:MessageId>
        </ns:GetMessageRequest>
    </soapenv:Body>
    </soapenv:Envelope>
    """

    headers["SOAPAction"] = "urn:GetMessageRequest"

    while True:
        time.sleep(1)  # строго 1 запрос в секунду

        resp = requests.post(
            BUSINESS_SERVICE_URL,
            data=get_message_body,
            headers=headers,
            proxies=PROXIES or None,
            verify=False
        )

        if resp.status_code != 200:
            return {'error': f"Ошибка опроса: {resp.status_code} {resp.text}"}

        resp_root = ET.fromstring(resp.text)
        status_elem = resp_root.find(".//{urn://x-artefacts-gnivc-ru/inplat/servin/OpenApiAsyncMessageConsumerService/types/1.0}ProcessingStatus")
        if status_elem is None:
            continue

        status = status_elem.text
        print(f"Статус: {status}")

        if status == "COMPLETED":
            print("Готово! Ответ получен:")
            print(resp.text)
            return {'success': resp.text}


def parse_ticket_response(xml_response):
    """Парсинг ответа с чеком"""
    root = ET.fromstring(xml_response)
    ticket_elem = root.find('.//{*}Ticket')

    if ticket_elem is None:
        return f"Ошибка: Ticket не найден в ответе {xml_response}"

    try:
        ticket = json.loads(ticket_elem.text)
    except json.JSONDecodeError as e:
        return f"Ошибка парсинга JSON: {e}\nТекст: {ticket_elem.text[:200]}"

    output = '' + ticket.get('address') + '\n'
    ticket = ticket.get('content')

    for k in ticket.keys():
        if k == 'rawData':
            continue
        if k == 'items':
            for i, item in enumerate(ticket['items'], 1):
                name = item.get('name', 'неизвестно')[:55]
                quantity = item.get('quantity', 0)
                price = item.get('price', 0) / 100
                total_item = item.get('sum', 0) / 100
                output += f"{i:2}. {name:<55}  {quantity} шт x {price:<7} руб = {total_item:.2f} руб \n"
        else:
            output += f'{k:<30}: {ticket.get(k)} \n'

    print(output)

    del ticket['rawData']
    return ticket


def get_data(qr_data, filename=None):
    response = get_answer(qr_data, filename=filename)
    if 'error' in response:
        return response.get('error')

    result = parse_ticket_response(response.get('success'))

    print(result)
    return result
