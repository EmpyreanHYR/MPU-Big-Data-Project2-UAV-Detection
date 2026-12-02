"""Authenticated H10 endpoint on the private tailnet, with per-request hardware locks."""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import signal
import subprocess

from serve_gui import BoundedHTTPServer, H10Engine, handler_factory
from pinp2_postprocess import load_policy


class RequestEngine:
    def __init__(self, model_dir, locks):
        self.model_dir, self.locks = model_dir, locks
        policy = load_policy()
        metadata = json.loads((model_dir / 'h10_metadata.json').read_text())
        digest = hashlib.sha256((model_dir / 'model.hef').read_bytes()).hexdigest()
        if digest != policy['hef_sha256'] or metadata['hef_sha256'] != digest:
            raise ValueError('H10 model checksum mismatch')
        identity = subprocess.check_output(['hailortcli', 'fw-control', 'identify'], text=True, timeout=10)
        if 'HAILO10H' not in identity:
            raise RuntimeError('HAILO10H device required')
        self.info = {'protocol': 'pinp2-demo-v1', 'backend': 'HAILO10H',
                     'H10_used': True, 'hef_sha256': digest, 'model_id': metadata['model_id'],
                     'weights_sha256': metadata['weights_sha256'], 'policy': policy}

    def detect(self, image):
        # Reuse the verified decoder and shared device locks; release the accelerator
        # after every frame so an idle web page cannot monopolize other device work.
        engine = H10Engine(self.model_dir, self.locks)
        try:
            return engine.detect(image)
        finally:
            engine.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bind', required=True)
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--model-dir', type=Path, required=True)
    parser.add_argument('--shared-lock', required=True)
    parser.add_argument('--additional-lock', required=True)
    args = parser.parse_args()
    address = ipaddress.ip_address(args.bind)
    if not (address.is_loopback or address in ipaddress.ip_network('100.64.0.0/10')):
        parser.error('Bind to loopback or a private Tailscale address')
    token = os.environ.get('PINP2_GUI_TOKEN', '')
    if len(token) < 32:
        parser.error('PINP2_GUI_TOKEN must contain at least 32 characters')
    engine = RequestEngine(args.model_dir, [args.shared_lock, args.additional_lock])
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with BoundedHTTPServer((args.bind, args.port), handler_factory(engine, token)) as server:
        server.timeout = 0.5
        print('PinP2 H10 web endpoint ready', flush=True)
        while running:
            server.handle_request()
        server.stopping = True


if __name__ == '__main__':
    main()
