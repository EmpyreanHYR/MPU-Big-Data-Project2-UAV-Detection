"""Browser detection with selectable cloud CPU and authenticated H10 backends."""
from pathlib import Path
import hashlib
import io
import json
import os
import sys
import threading
import time
import urllib.request
import urllib.error
from typing import Literal

import numpy as np
import onnxruntime as ort
from PIL import Image, UnidentifiedImageError
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/evaluation'))
from detection_eval import prepare, postprocess, nms

MODEL = Path(os.environ['UAV_ONNX_MODEL'])
MODEL_SHA = hashlib.sha256(MODEL.read_bytes()).hexdigest()
options = ort.SessionOptions()
options.intra_op_num_threads = 2
options.inter_op_num_threads = 1
session = ort.InferenceSession(str(MODEL), options, providers=['CPUExecutionProvider'])
lock = threading.Lock()
Image.MAX_IMAGE_PIXELS = 20_000_000
app = FastAPI(title='PinP2 Cloud Detection', docs_url=None, redoc_url=None)
UI_ROOT = Path(__file__).with_name('web_ui')
SAMPLES_ROOT = Path(os.environ.get('UAV_DEMO_SAMPLES', ROOT/'outputs/web_demo_samples')).resolve()
app.mount('/ui', StaticFiles(directory=UI_ROOT), name='ui')
H10_URL = os.environ.get('UAV_H10_URL', '').rstrip('/')
H10_TOKEN = os.environ.get('UAV_H10_TOKEN', '')
H10_HEF_SHA = 'ad2d561f768bb31262ddad49b1a5b55a0d05fba8a339bc4860df8fcd9d730c15'
remote_http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def sample_catalog():
    manifest = SAMPLES_ROOT/'manifest.json'
    if not manifest.is_file():
        return {}
    return {row['id']: row for row in json.loads(manifest.read_text())['samples']}


@app.get('/api/samples')
def samples():
    return {'samples': [{'id': key, 'title': row['title'],
                         'url': '/api/samples/'+key+'/image'}
                        for key, row in sample_catalog().items()]}


@app.get('/api/samples/{sample_id}/image')
def sample_image(sample_id: str):
    row = sample_catalog().get(sample_id)
    if row is None:
        raise HTTPException(404, '未找到样例图片')
    path = (SAMPLES_ROOT/row['filename']).resolve()
    if not path.is_relative_to(SAMPLES_ROOT) or not path.is_file():
        raise HTTPException(404, '未找到样例图片')
    return FileResponse(path, media_type='image/jpeg', headers={'Cache-Control': 'public, max-age=86400'})


def h10_request(path, payload=None):
    if not H10_URL or not H10_TOKEN:
        raise HTTPException(503, 'H10 尚未连接')
    request = urllib.request.Request(H10_URL + path, data=payload, headers={
        'Authorization': 'Bearer ' + H10_TOKEN, 'Content-Type': 'image/png'})
    try:
        with remote_http.open(request, timeout=4 if payload is None else 35) as response:
            result = json.loads(response.read(2 * 1024 * 1024))
    except urllib.error.HTTPError as exc:
        raise HTTPException(503, 'H10 设备忙或连接异常，请稍后重试') from exc
    except (OSError, ValueError, TimeoutError) as exc:
        raise HTTPException(503, 'H10 连接中断，请检查设备连接') from exc
    return result


def h10_health():
    result = h10_request('/health')
    if (result.get('protocol') != 'pinp2-demo-v1' or result.get('H10_used') is not True
            or result.get('hef_sha256') != H10_HEF_SHA):
        raise HTTPException(503, 'H10 模型连接校验失败')
    return result


@app.get('/api/backends')
def backends():
    try:
        h10_health()
        available, message = True, '已连接'
    except HTTPException as exc:
        available, message = False, exc.detail
    return {'default': 'cpu', 'backends': [
        {'id': 'cpu', 'label': '云端 CPU', 'available': True, 'message': '已就绪', 'min_confidence': 0.01},
        {'id': 'h10', 'label': 'HAILO10H', 'available': available, 'message': message, 'min_confidence': 0.25}]}


@app.get('/api/health')
def health():
    return {'status': 'ok', 'backend': 'ONNX Runtime CPU FP32', 'H10_used': False,
            'model_sha256': MODEL_SHA, 'input': 640, 'nms_iou': 0.4}


@app.post('/api/detect')
async def detect(request: Request, confidence: float = 0.25,
                 backend: Literal['cpu', 'h10'] = 'cpu'):
    if not 0.01 <= confidence <= 0.99:
        raise HTTPException(422, 'Confidence must be between 0.01 and 0.99')
    if backend == 'h10' and confidence < 0.25:
        raise HTTPException(422, 'H10 置信度最低为 0.25')
    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body) > 8 * 1024 * 1024:
            raise HTTPException(413, 'Image limit: 8 MB')
    try:
        image = Image.open(io.BytesIO(body))
        image.load()
        if image.width * image.height > Image.MAX_IMAGE_PIXELS:
            raise ValueError('Image limit: 20 megapixels')
        image = image.convert('RGB')
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(422, 'Please upload a valid image smaller than 20 megapixels')
    # Inference runs off the event loop; reject excess work instead of queuing uploads.
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(infer_h10 if backend == 'h10' else infer, image, confidence)


def infer_h10(image, confidence):
    started = time.perf_counter()
    # The browser never receives device credentials or controls the upstream URL.
    h10_health()
    encoded = io.BytesIO()
    image.save(encoded, format='PNG')
    result = h10_request('/detect', encoded.getvalue())
    try:
        boxes = np.asarray(result['boxes_xyxy_score_class'], dtype=float).reshape(-1, 6)
        if not np.isfinite(boxes).all() or np.any(boxes[:, 5] != 0):
            raise ValueError('Invalid boxes')
        if result['image_size'] != list(image.size):
            raise ValueError('Image dimensions differ')
        boxes = boxes[boxes[:, 4] >= confidence]
        pipeline_ms = float(result['pipeline_ms'])
        if not np.isfinite(pipeline_ms):
            raise ValueError('Invalid timing')
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(502, 'H10 返回的检测结果无效') from exc
    return {'boxes': boxes.tolist(), 'width': image.width, 'height': image.height,
            'pipeline_ms': round(pipeline_ms, 1), 'request_ms': round((time.perf_counter()-started)*1000, 1),
            'backend': 'HAILO10H', 'backend_id': 'h10', 'H10_used': True}


def infer(image, confidence):
    if not lock.acquire(blocking=False):
        raise HTTPException(429, 'Detector busy; try again shortly')
    try:
        started = time.perf_counter()
        x, geometry = prepare(image)
        raw = session.run(None, {session.get_inputs()[0].name: x})[0]
        boxes = postprocess(raw, 'e2e', geometry, confidence=confidence)
        if len(boxes):
            boxes = boxes[nms(boxes[:, :4], boxes[:, 4], 0.4)]
        return {'boxes': boxes.tolist(), 'width': image.width, 'height': image.height,
                'pipeline_ms': round((time.perf_counter() - started) * 1000, 1),
                'backend': '云端 CPU', 'backend_id': 'cpu', 'H10_used': False}
    finally:
        lock.release()


@app.get('/', response_class=HTMLResponse)
def index():
    return (ROOT/'website/index.html').read_text()


@app.get('/webui/', response_class=HTMLResponse)
def workstation():
    return HTML


HTML = (UI_ROOT/'index.html').read_text()
