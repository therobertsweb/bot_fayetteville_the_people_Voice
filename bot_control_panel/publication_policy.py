"""Cuentas cuyos borradores puede publicar el bot de diez minutos.

Esta política se instala también junto al CLI en bot_publica_10min.
"""
import re

from bs4 import BeautifulSoup

ALLOWED_ROLES = frozenset({'admin', 'advertiser'})


def user_roles(page):
    """Asociar cada enlace a su propia tarjeta; nunca inferir un rol ausente."""
    if isinstance(page, str):
        page = BeautifulSoup(page, 'html.parser')
    listing = page.select_one('.user-list')
    if listing is None:
        raise ValueError('No se reconoce el listado de usuarios; renueva la sesión.')
    cards = listing.select('.user-card')
    if not cards and listing.select('a[href]'):
        raise ValueError('No se reconocen las tarjetas y roles de las cuentas.')
    result = {}
    for card in cards:
        links = {link['href'] for link in card.select('a[href]')
                 if re.fullmatch(r'/admin/users/\d+/posts', link['href'])}
        if len(links) != 1:
            raise ValueError('No se pudo identificar la cuenta de una tarjeta de usuario.')
        path = links.pop()
        # La insignia Publisher/Commenter es un permiso antiguo, no el rol
        # actual. El formulario de rol es la fuente preferida cuando existe.
        selectors = card.select('select[name=role]')
        if selectors:
            role = None
            if len(selectors) == 1:
                selector = selectors[0]
                form = selector.find_parent('form')
                identifier = path.split('/')[3]
                selected = selector.select('option[selected]')
                if (form is not None and form.get('action') == f'/admin/role/{identifier}'
                        and len(selected) == 1):
                    role = selected[0].get('value', '').strip().casefold() or None
        else:
            roles = card.select('.user-role')
            role = roles[0].get_text(' ', strip=True).casefold() if len(roles) == 1 else None
        if path in result and result[path] != role:
            raise ValueError('El rol de una cuenta cambió durante la consulta.')
        result[path] = role
    return result


def merge_roles(current, incoming):
    for path, role in incoming.items():
        if path in current and current[path] != role:
            raise ValueError('El rol de una cuenta cambió durante la consulta.')
        current[path] = role
