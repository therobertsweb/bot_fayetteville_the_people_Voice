"""Bloqueos explícitos; una pausa no es una declaración jurídica de infracción."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT.parent) not in sys.path:
    sys.path.insert(0, str(ROOT.parent))
PROJECT = next((parent for parent in (ROOT, *ROOT.parents)
                if (parent / 'bot_publica_10min/AUDITORIA/politica.json').is_file()), ROOT)
POLICY = PROJECT / 'bot_publica_10min/AUDITORIA/politica.json'


def policy_read():
    try:
        policy = json.loads(POLICY.read_text())
        if policy.get('version') != 1 or not isinstance(policy.get('bots'), dict):
            raise ValueError()
        return policy
    except (OSError, ValueError):
        raise RuntimeError('No se puede comprobar la política de derechos; operación bloqueada') from None


def reason_for(script):
    script = Path(script).resolve()
    policy = policy_read()
    # The review was recorded before the project moved from Linux to macOS.
    # Preserve its code hashes and match the script by its project-relative path.
    matches = [entry for entry in policy['bots'].values()
               if Path(str(entry['script']).split('/Desktop/', 1)[-1]) == script.relative_to(PROJECT)]
    if not matches:
        return 'Bot sin revisión de derechos registrada'
    for entry in matches:
        if entry['state'] == 'hold':
            return entry['reason']
        if entry['state'] not in ('metadata_only', 'first_party_comments', 'original_editorial', 'reviewed_dispatch', 'original_election_briefs'):
            return 'Modo no autorizado; falta revisión de derechos'
        expected = entry.get('script_sha256')
        if not expected or hashlib.sha256(script.read_bytes()).hexdigest() != expected:
            return 'El código cambió desde la revisión; revisar antes de reactivar'
    return None


def require_runtime_clearance(script):
    # --help y las consultas del publicador no escriben ni recopilan fuentes externas.
    args = set(sys.argv[1:])
    if args & {'--help', '-h'}:
        return
    if Path(script).parent.name in ('bot_publica', 'bot_publica_10min') and args & {'--check', '--reconcile'} and not args & {'--run', '--once'}:
        return
    try:
        reason = reason_for(script)
    except (OSError, RuntimeError):
        reason = 'Política de derechos no disponible'
    if reason:
        print('PAUSA POR DERECHOS: ' + reason + '. Consulte AUDITORIA/INFORME_COPYRIGHT.md.', file=sys.stderr)
        raise SystemExit(78)


def require_publication_review(post_id=None):
    """Segunda barrera en los métodos de envío, incluso si se importan sin main."""
    if policy_read().get('article_publication') == 'reviewed_new_originals':
        if post_id is not None:
            from AUDITORIA.editorial import approved
            if not approved(post_id):
                raise RuntimeError('Historical article has no original-content review record')
        return
    if policy_read().get('article_publication') != 'blocked_pending_evidence':
        raise RuntimeError('Política de publicación no reconocida; requiere implementación y revisión')
    raise RuntimeError('Publicación pausada: faltan evidencias de derechos de texto e imagen por artículo')
