#!/usr/bin/env python3
"""Conectar el panel por socket y guardar el enlace del túnel temporal."""
import json
import re
import signal
import subprocess

from app import PRIVATE, SETTINGS, private_json, settings

def main():
    socket_path = PRIVATE / 'panel.sock'
    if not socket_path.exists():
        raise SystemExit('Inicia primero el panel con python3 app.py')
    # Quick Tunnel's CLI requires --hello-world or --url to select that mode.
    # Configured ingress takes precedence, so all traffic uses the Unix socket.
    config_path = PRIVATE / 'cloudflare.yml'
    config_path.touch(mode=0o600, exist_ok=True)
    config_path.write_text('ingress:\n  - service: ' + json.dumps('unix:' + str(socket_path)) + '\n')
    config_path.chmod(0o600)
    process = subprocess.Popen(['cloudflared', 'tunnel', '--config', str(config_path), '--hello-world'],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    def stop(signum, frame):
        if process.poll() is None:
            process.terminate()
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        for line in process.stdout:
            print(line, end='', flush=True)
            match = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com\b', line)
            if match:
                url = match.group()
                config = settings()
                config['public_urls'] = [url]
                private_json(SETTINGS, config)
                path = PRIVATE / 'enlace.txt'
                private_json(PRIVATE / 'tunnel.json', {'url': url, 'socket': str(socket_path)})
                path.touch(mode=0o600, exist_ok=True)
                path.write_text(url + '\n')
                path.chmod(0o600)
        return process.wait()
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=35)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

if __name__ == '__main__':
    raise SystemExit(main())
