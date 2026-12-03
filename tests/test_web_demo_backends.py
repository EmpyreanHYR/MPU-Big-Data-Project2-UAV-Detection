"""Backend routing tests without loading a model or requiring H10 hardware."""
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import numpy as np

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


class WebBackends(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.NamedTemporaryFile() as model:
            model.write(b'non-model test fixture')
            model.flush()
            with patch.dict(os.environ, {'UAV_ONNX_MODEL': model.name}), patch.dict(sys.modules, {'onnxruntime': MagicMock()}):
                spec = importlib.util.spec_from_file_location('pinp2_web_under_test', ROOT/'scripts/deployment/web_demo.py')
                cls.web = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(cls.web)
        cls.client = TestClient(cls.web.app)
        encoded = io.BytesIO()
        Image.new('RGB', (40, 30)).save(encoded, 'PNG')
        cls.image = encoded.getvalue()

    def request(self, backend, confidence=0.25):
        return self.client.post(f'/api/detect?backend={backend}&confidence={confidence}',
                                content=self.image, headers={'Content-Type': 'image/png'})

    def test_cpu_routes_only_to_cpu(self):
        with patch.object(self.web, 'infer', return_value={'backend_id': 'cpu'}) as cpu, patch.object(self.web, 'infer_h10') as h10:
            self.assertEqual(self.request('cpu').json()['backend_id'], 'cpu')
            cpu.assert_called_once()
            h10.assert_not_called()

    def test_h10_filters_scores_and_exports_actual_backend(self):
        health = {'protocol': 'pinp2-demo-v1', 'H10_used': True, 'hef_sha256': self.web.H10_HEF_SHA}
        result = {'boxes_xyxy_score_class': [[1, 2, 8, 9, .3, 0], [10, 10, 20, 20, .8, 0]],
                  'image_size': [40, 30], 'pipeline_ms': 12.3}
        with patch.object(self.web, 'h10_request', side_effect=[health, result]), patch.object(self.web, 'infer') as cpu:
            response = self.request('h10', .5)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()['boxes']), 1)
            self.assertTrue(response.json()['H10_used'])
            self.assertEqual(response.json()['backend_id'], 'h10')
            cpu.assert_not_called()

    def test_disconnected_h10_never_falls_back_to_cpu(self):
        with patch.object(self.web, 'h10_request', side_effect=HTTPException(503, 'offline')), patch.object(self.web, 'infer') as cpu:
            self.assertEqual(self.request('h10').status_code, 503)
            cpu.assert_not_called()

    def test_wrong_h10_identity_is_rejected(self):
        with patch.object(self.web, 'h10_request', return_value={'H10_used': False}):
            self.assertEqual(self.request('h10').status_code, 503)

    def test_h10_confidence_floor_and_invalid_backend(self):
        with patch.object(self.web, 'h10_request') as remote:
            self.assertEqual(self.request('h10', .1).status_code, 422)
            self.assertEqual(self.request('http://other-host').status_code, 422)
            remote.assert_not_called()

    def test_gallery_serves_only_manifest_images(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root/'sample.jpg').write_bytes(self.image)
            manifest = {'samples': [
                {'id': 'demo', 'title': '演示图片', 'filename': 'sample.jpg'},
                {'id': 'escape', 'title': 'invalid', 'filename': '../outside.jpg'}]}
            (root/'manifest.json').write_text(json.dumps(manifest))
            with patch.object(self.web, 'SAMPLES_ROOT', root):
                catalog = self.client.get('/api/samples').json()['samples']
                self.assertEqual(catalog[0], {'id': 'demo', 'title': '演示图片',
                                             'url': '/api/samples/demo/image'})
                self.assertEqual(self.client.get(catalog[0]['url']).content, self.image)
                self.assertEqual(self.client.get('/api/samples/missing/image').status_code, 404)
                self.assertEqual(self.client.get('/api/samples/escape/image').status_code, 404)

    def test_ui_assets_are_available(self):
        self.assertEqual(self.client.get('/ui/studio.css').status_code, 200)
        self.assertEqual(self.client.get('/ui/studio.js').status_code, 200)

    def test_ui_and_backend_status(self):
        with patch.object(self.web, 'h10_health', side_effect=HTTPException(503, 'offline')):
            status = self.client.get('/api/backends').json()
            self.assertFalse(status['backends'][1]['available'])
            self.assertNotIn('token', str(status).lower())
        home = self.client.get('/').text
        self.assertIn('href="./webui/"', home)
        self.assertIn('href="./presentation/"', home)
        html = self.client.get('/webui/').text
        self.assertIn('<select id="backend">', html)
        self.assertIn('HAILO10H', html)
        self.assertNotIn('此服务器未连接', html)
        self.assertNotIn('上传帧仅在内存处理', html)


if __name__ == '__main__':
    unittest.main()
