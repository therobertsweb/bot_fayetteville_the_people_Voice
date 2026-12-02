"""Persistent administrator credentials; never return the password to the UI."""
import os
from pathlib import Path
import tempfile

ACCOUNT = Path(__file__).resolve().parent.parent / 'bot_publica_10min/account.txt'


def read_account(path=ACCOUNT, allow_empty=False):
    path = Path(path)
    if not path.exists():
        if allow_empty:
            return None
        raise RuntimeError('Configura la cuenta administradora en account.txt o en Cuentas del publicador')
    rows = [line for line in path.read_text(encoding='utf-8-sig').splitlines()
            if line.strip() and not line.lstrip().startswith('#')]
    if not rows and allow_empty:
        return None
    if len(rows) != 1:
        raise RuntimeError('account.txt debe contener una sola cuenta: correo|contraseña')
    email, separator, password = rows[0].partition('|')
    email = email.strip()
    if not separator or '@' not in email or any(c in email for c in '\r\n\0| ') or not password or '\0' in password:
        raise RuntimeError('Completa account.txt con el formato correo|contraseña')
    path.chmod(0o600)
    return {'email': email, 'password': password}


def save_account(email, password, path=ACCOUNT):
    if '@' not in email or any(c in email for c in '\r\n\0| ') or not password or any(c in password for c in '\r\n\0'):
        raise ValueError('Correo o contraseña inválidos')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.account-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            file.write(email.strip() + '|' + password + '\n')
        os.replace(temporary, path)
        path.chmod(0o600)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def create_template(path=ACCOUNT):
    path = Path(path)
    if path.exists():
        return
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as file:
        file.write('# Cuenta administradora del periódico. Formato de la única línea activa:\n'
                   '# correo@ejemplo.com|contraseña\n'
                   '# Puedes guardarla con: python3 inspect_panel.py --save-account\n')
