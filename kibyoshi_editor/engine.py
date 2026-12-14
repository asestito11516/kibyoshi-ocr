"""NDL layout ordering + PARSEQ token scores; polygon masking in source pixels."""
import hashlib
import math
import sys
import threading
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parents[1]
MODEL_ROOT = ROOT / 'ndlkotenocr-lite' / 'src'
LOCK = threading.Lock()


def open_image(path):
    with Image.open(path) as image:
        return ImageOps.exif_transpose(image).convert('RGB')


def validate_polygon(points, size):
    if not isinstance(points, list) or not 3 <= len(points) <= 5000:
        raise ValueError('Draw a closed region with at least three points.')
    width, height = size
    polygon = []
    for point in points:
        if not isinstance(point, list) or len(point) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in point):
            raise ValueError('Invalid polygon coordinate.')
        x, y = point
        if not 0 <= x <= width or not 0 <= y <= height:
            raise ValueError('Selection falls outside the page.')
        polygon.append((round(x), round(y)))
    area = abs(sum(polygon[i][0] * polygon[(i+1) % len(polygon)][1] - polygon[(i+1) % len(polygon)][0] * polygon[i][1] for i in range(len(polygon)))) / 2
    if area < 25:
        raise ValueError('Selection is too small; select a text line or block.')
    return polygon


def masked_region(image, points):
    polygon = validate_polygon(points, image.size)
    mask = Image.new('L', image.size)
    ImageDraw.Draw(mask).polygon(polygon, fill=255)
    bounds = mask.getbbox()
    # White outside the lasso, including artwork within its rectangular bounds.
    crop = Image.composite(image, Image.new('RGB', image.size, 'white'), mask).crop(bounds)
    return crop, bounds[:2]


def decode_logits(logits, charset):
    logits = np.asarray(logits, dtype=np.float64)
    probabilities = np.exp(logits - logits.max(axis=-1, keepdims=True))
    probabilities /= probabilities.sum(axis=-1, keepdims=True)
    characters = []
    for scores in probabilities:
        index = int(scores.argmax())
        if index == 0:
            break
        # A charset entry can contain several code points; all inherit its token score.
        for character in charset[index-1]:
            characters.append({'char': character, 'confidence': round(float(scores[index]), 6)})
    return ''.join(c['char'] for c in characters), characters


class Engine:
    def __init__(self):
        self.recognizer = self.detector = None

    def load(self):
        if self.recognizer is not None:
            return
        sys.path.insert(0, str(MODEL_ROOT))
        from parseq import PARSEQ
        from rtmdet import RTMDet
        from yaml import safe_load
        charset = list(safe_load((MODEL_ROOT / 'config/NDLmoji.yaml').read_text(encoding='utf-8'))['model']['charset_train'])
        self.recognizer = PARSEQ(str(MODEL_ROOT / 'model/parseq-ndl-32x384-tiny-10.onnx'), charset, device='cpu')
        self.detector = RTMDet(str(MODEL_ROOT / 'model/rtmdet-s-1280x1280.onnx'), str(MODEL_ROOT / 'config/ndl.yaml'), score_threshold=.3, conf_thresold=.3, iou_threshold=.3, device='cpu')

    def recognize(self, image):
        tensor = self.recognizer.preprocess(np.array(image))
        logits = self.recognizer.session.run(self.recognizer.output_names, {self.recognizer.input_names[0]: tensor})[0][0]
        return decode_logits(logits, self.recognizer.charlist)

    def run(self, image, polygon=None, mode='block'):
        if mode not in ('block', 'line'):
            raise ValueError('Mode must be block or line.')
        with LOCK:
            self.load()
            crop, (ox, oy) = masked_region(image, polygon) if polygon else (image, (0, 0))
            if mode == 'line':
                boxes = [(0, 0, crop.width, crop.height, None)]
            else:
                from ndl_parser import convert_to_xml_string3
                from reading_order.xy_cut.eval import eval_xml
                detected = self.detector.detect(np.array(crop))
                result = [{0: []}, {i: [] for i in range(16)}]
                for det in detected:
                    result[1][det['class_index']].append([*map(int, det['box']), float(det['confidence'])])
                xml = convert_to_xml_string3(crop.width, crop.height, 'region.png', list(self.detector.classes.values()), result, score_thr=.3, min_bbox_size=5, use_block_ad=False)
                root = ET.fromstring('<OCRDATASET>' + xml + '</OCRDATASET>')
                eval_xml(root, logger=None)
                boxes = [(int(n.get('X')), int(n.get('Y')), int(n.get('WIDTH')), int(n.get('HEIGHT')), float(n.get('CONF', 0))) for n in root.findall('.//LINE')]
            lines = []
            for x, y, w, h, detection in boxes:
                x, y, right, bottom = max(0, x), max(0, y), min(crop.width, x+w), min(crop.height, y+h)
                if right <= x or bottom <= y:
                    continue
                text, characters = self.recognize(crop.crop((x, y, right, bottom)))
                lines.append(dict(text=text, machine_text=text, characters=characters, bbox=[x+ox, y+oy, right-x, bottom-y], detection_confidence=detection, reviewed=False))
            return lines


def provenance():
    paths = [MODEL_ROOT / 'model/parseq-ndl-32x384-tiny-10.onnx', MODEL_ROOT / 'model/rtmdet-s-1280x1280.onnx', MODEL_ROOT / 'config/NDLmoji.yaml', Path(__file__)]
    return {'engine': 'NDL Kotenseki OCR-Lite / PARSEQ tiny, CPU', 'sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}, 'confidence': 'Softmax score of the selected PARSEQ token; uncalibrated, not an accuracy guarantee.', 'reading_order': 'NDL XY-cut within blocks; manual region order across selections.'}
