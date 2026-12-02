"""Instalación idempotente de las pausas, con copia de los archivos modificados."""
import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent
DESKTOP = ROOT.parent.parent
PANEL = DESKTOP / 'bot_control_panel'
REGISTRY = PANEL / 'monitoring/private/bots.json'
BACKUP = ROOT / '.private/backup'


def backup(path):
    destination = BACKUP / path.relative_to(DESKTOP)
    if not destination.exists():
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copy2(path, destination)


def save(path, content):
    if path.read_text() == content:
        return
    ast.parse(content) if path.suffix == '.py' else None
    backup(path)
    path.write_text(content)


def shim(folder):
    target = folder / 'copyright_guard.py'
    if not target.exists():
        target.symlink_to(ROOT / 'copyright_guard.py')


def main():
    registry = json.loads(REGISTRY.read_text())
    policy = dict(version=1, reviewed_at=datetime.now(timezone.utc).isoformat(),
                  article_publication='blocked_pending_evidence', bots={}, watched_code={})
    reason = 'Faltan evidencias de permisos para textos e imágenes y revisión por artículo'
    scripts = set()
    for name, entry in registry.items():
        script_arg = next((a for a in entry['argv'] if a.endswith('.py')), None)
        if not script_arg:
            continue
        script = (Path(entry['cwd']) / script_arg).resolve()
        publisher = name.startswith('publisher') or name in ('publicher_localnews', 'bot_publica_10min', 'codex-publica-bot')
        if publisher:
            entry['copyright_hold'] = reason
            entry['panel_visible'] = True
            if script.exists():
                scripts.add(script)
        policy['bots'][name] = dict(script=str(script), state='hold' if publisher else 'first_party_comments',
                                   reason=reason if publisher else 'Comentarios sobre contenido del propio sitio; no se certifican los derechos del archivo histórico')
    extra = DESKTOP / 'conspiration_bot/publisher_entertainment/article_creator.py'
    if extra.exists():
        scripts.add(extra)
        policy['bots']['conspiration_entertainment_copy'] = dict(script=str(extra), state='hold', reason=reason)
    for script in scripts:
        shim(script.parent)
        text = script.read_text()
        if 'require_runtime_clearance(__file__)' not in text:
            tree = ast.parse(text)
            func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
            first = func.body[0]
            position = first.end_lineno if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str) else first.lineno - 1
            lines = text.splitlines(keepends=True)
            lines.insert(position, '    import copyright_guard\n    copyright_guard.require_runtime_clearance(__file__)\n')
            save(script, ''.join(lines))
    for folder in (DESKTOP / 'bot_publica', DESKTOP / 'bot_publica_10min'):
        path = folder / 'site_adapter.py'
        old = '    def request(self, path, data=None):\n'
        replacement = old + '        if data is not None:\n            import copyright_guard\n            copyright_guard.require_publication_review()\n'
        text = path.read_text()
        if 'require_publication_review' not in text:
            save(path, text.replace(old, replacement, 1))
    shim(PANEL)
    for filename, marker in (
        ('bot_image_guard.py', '    base = urlsplit(base_url)\n'),
        ('news_drafts.py', '        validate_draft(draft)\n'),
    ):
        path = PANEL / filename
        text = path.read_text()
        if 'require_publication_review' not in text:
            indent = '        ' if filename == 'news_drafts.py' else '    '
            text = text.replace(marker, indent + 'import copyright_guard\n' + indent + 'copyright_guard.require_publication_review()\n' + marker, 1)
            save(path, text)
    path = PANEL / 'catalog.py'
    text = path.read_text()
    if "entry.get('copyright_hold')" not in text:
        text = text.replace("return name in ESSENTIAL_BOTS or entry.get('panel_visible') is True", "return name in ESSENTIAL_BOTS or entry.get('panel_visible') is True or bool(entry.get('copyright_hold'))")
        text = text.replace("    if action != 'stop':\n", "    if action != 'stop':\n        if entry.get('copyright_hold'):\n            raise ValueError('Pausa por derechos: ' + entry['copyright_hold'])\n", 1)
        text = text.replace("    return dict(id=name, name=label, group=group, active=bool(pids), pids=pids,", "    if entry.get('copyright_hold'):\n        status = 'Pausa por derechos'\n        warnings.append(entry['copyright_hold'])\n    return dict(id=name, name=label, group=group, active=bool(pids), pids=pids,", 1)
        save(path, text)
    save(REGISTRY, json.dumps(registry, ensure_ascii=False, indent=2))
    electoral = DESKTOP / 'bot_publica_10min/ELECCIONES/bot.py'
    policy['bots']['elecciones'] = dict(script=str(electoral), state='metadata_only', reason='Descubrimiento local y vigilancia de enlaces oficiales; sin publicación remota')
    for entry in policy['bots'].values():
        path = Path(entry['script'])
        entry['script_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
    path = ROOT / 'politica.json'
    if path.exists():
        raise RuntimeError('La política ya existe; no sobrescribir decisiones de revisión posteriores')
    path.write_text(json.dumps(policy, ensure_ascii=False, indent=2) + '\n')
    print('Pausas instaladas en', len(scripts), 'programas; copias conservadas en AUDITORIA/.private/backup.')


if __name__ == '__main__':
    main()
