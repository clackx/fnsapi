"""QR code extraction from receipt scans (images and PDFs)."""
import io
import os
import re
import tempfile
import traceback

# gif exclusive processing
from PIL import Image

# not really needed, pyzbar used to decode
from qreader import QReader

# processing part
import cv2
from pdf2image import convert_from_bytes
import numpy as np

qr_pattern = re.compile(r't=[A-Za-z0-9]+&s=[0-9]*\.[0-9]+&[A-Za-z]+=[0-9]+&i=[0-9]+&[A-Za-z]+=[0-9]+&n=[0-9]')
qreader = QReader(model_size='m', min_confidence=0.5)


# used qreader but any lightweight would suffice (to free dependencies from torch etc)
def detect_qr(img: np.array) -> list[np.array]:
    cropped_qrs = []
    h, w = img.shape
    qrs = qreader.detect(image=img)
    for qr in qrs:
        x1, y1, x2, y2 = qr['bbox_xyxy'].astype(int)
        x1, y1, x2, y2 = max(x1 - 10, 0), max(y1 - 10, 0), min(x2 + 10, w), min(y2 + 10, h)
        cropped_img = img[y1:y2, x1:x2]
        cropped_img = np.pad(cropped_img, pad_width=((10, 10), (10, 10)), mode='constant', constant_values=255)
        cropped_qrs.append(cropped_img)

    return cropped_qrs


def qr_read(img, verify=0) -> list[str]:
    result = []

    qrs = qreader.detect_and_decode(img)
    qrs = list(filter(None, qrs))
    for qr in qrs:
        if verify and qr_pattern.match(qr):
            result.append(qr)
        else:
            result.append(qr)

    return result


def shapesearch(img: np.array) -> list[np.array]:
    potential_scan = []
    # find general area of qr
    h, w = img.shape
    area = cv2.medianBlur(img, 5)
    # sharp
    kernel = np.array([[-1, -1, -1], [-1, 9, -1], [-1, -1, -1]])
    area = cv2.filter2D(area, -1, kernel)

    hist, _ = np.histogram(area, bins=5, range=[0, 256])
    color_arg = hist.argmax()

    if color_arg >= 3:
        area = cv2.threshold(area, 200, 255, cv2.THRESH_BINARY_INV)[1]
    elif color_arg <= 2:
        area = cv2.threshold(area, 100, 255, cv2.THRESH_BINARY_INV)[1]
    # square
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    area = cv2.morphologyEx(area, cv2.MORPH_CLOSE, kernel, iterations=2)
    area = cv2.morphologyEx(area, cv2.MORPH_CLOSE, kernel, iterations=3)

    cnts = cv2.findContours(area, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cnts = cnts[0] if len(cnts) == 2 else cnts[1]
    tot_area = img.shape[0] * img.shape[1]
    min_area = int(tot_area * 0.003)
    max_area = int(tot_area * 0.018)

    for c in cnts:
        area = cv2.contourArea(c)
        x, y, w_x, h_y = cv2.boundingRect(c)
        if area > min_area and area < max_area and h >= 0.4 * w and w >= 0.4 * h:
            x1, y1, x2, y2 = max(x - 10, 0), max(y - 10, 0), min(x + 10 + w_x, w), min(y + 10 + h_y, h)

            ROI = img[y1:y2, x1:x2]
            ROI = np.pad(ROI, pad_width=((14, 14), (14, 14)), mode='constant', constant_values=255)
            potential_scan.append(ROI)

    return potential_scan


def qr_upgrade(img: np.array, sharp_sigma=3) -> np.array:
    hist, _ = np.histogram(img, bins=5, range=[0, 256])
    color_arg = hist.argmax()
    # sharpmask for next step
    gmask = cv2.GaussianBlur(img, (0, 0), sharp_sigma)

    if color_arg >= 3:
        _, img = cv2.threshold(img, 220, 255, cv2.THRESH_BINARY_INV)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        img = cv2.morphologyEx(img, cv2.MORPH_CLOSE, kernel, iterations=2)
    else:
        _, img = cv2.threshold(img, 120, 255, cv2.THRESH_BINARY_INV)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        img = cv2.morphologyEx(img, cv2.MORPH_CLOSE, kernel, iterations=2)

    # inner fill and sharpening
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    img = cv2.morphologyEx(img, cv2.MORPH_CLOSE, kernel=kernel, iterations=2)
    img = cv2.morphologyEx(img, cv2.MORPH_CLOSE, kernel=kernel, iterations=2)

    img = cv2.bitwise_not(img)

    # blurring pre sharp
    img = cv2.medianBlur(img, 3)

    img = cv2.addWeighted(img, 3.0, gmask, -2.0, 0)

    return img


# capture as many qrs as possible even with lame quality
def img_processing(img) -> list[str]:
    qrs_decoded = []

    if type(img) != np.ndarray:
        # pdf parsing
        img = np.array(img)
        img = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)

    detected_qrs = detect_qr(img)
    for qr in detected_qrs:
        qr_processed = qr_read(qr, verify=1)
        qrs_decoded.extend(qr_processed)
        if len(qr_processed) == 0:
            qr = qr_upgrade(qr)
            qr_processed = qr_read(qr, verify=1)
            qrs_decoded.extend(qr_processed)

    tiles = shapesearch(img)

    for tile in tiles:
        qrs = qr_read(tile)
        if len(qrs) > 0:
            qrs_decoded.extend(qrs)
        else:
            qr = qr_upgrade(tile)
            qrs = qr_read(qr)
            qrs_decoded.extend(qrs)

    return qrs_decoded


def extract_qr_codes(file_loaded) -> dict:
    resp = {'reason': 'Unspecified error', 'tax_qr': [], 'other_qr': 0}
    filename = file_loaded.filename

    file_content = file_loaded.file.read()

    file_ext = os.path.splitext(filename)[1].lower()
    qrs_decoded = []
    try:
        if file_ext == '.pdf':
            with tempfile.TemporaryDirectory() as path_temp:
                pages = convert_from_bytes(pdf_file=file_content, output_folder=path_temp, dpi=500)

                for page in pages:
                    qrs_done = img_processing(page)
                    qrs_decoded.extend(qrs_done)

        elif file_ext in ['.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.tif', '.webp', '.jfif']:
            nparr = np.frombuffer(file_content, np.uint8)
            page = cv2.imdecode(nparr, cv2.IMREAD_GRAYSCALE)

            if page is None:
                resp['reason'] = 'Failed to decode image'
                return resp

            qrs_done = img_processing(page)
            qrs_decoded.extend(qrs_done)

        elif file_ext == '.gif':
            with Image.open(io.BytesIO(file_content)) as gif:
                for frame in range(gif.n_frames):
                    gif.seek(frame)
                    page = gif.convert('RGB')
                    qrs_done = img_processing(page)
                    qrs_decoded.extend(qrs_done)

        else:
            resp['reason'] = 'Unsupported format'

        qrs_decoded = list(set(qrs_decoded))

        qrs_tax = [i for i in qrs_decoded if qr_pattern.match(i)]
        if len(qrs_tax) > 0:
            resp['reason'] = 'Success'
            resp['tax_qr'] = qrs_tax
            resp['other_qr'] = len(qrs_decoded) - len(qrs_tax)
        else:
            resp['reason'] = 'No tax qrs found'
            resp['other_qr'] = len(qrs_decoded) - len(qrs_tax)
        resp['decoded'] = qrs_decoded
        resp['ext'] = file_ext
        return resp
    except Exception:
        return traceback.format_exc()
