from pathlib import Path
import json
import re
import sys
from playwright.sync_api import sync_playwright, expect
from werkzeug.security import check_password_hash

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import catalog
password = (root/'private/acceso.txt').read_text().split('Contraseña: ', 1)[1].strip()
settings = json.loads((root/'private/settings.json').read_text())
assert check_password_hash(settings['password_hash'], password), 'La contraseña inicial fue cambiada; no se intentó el acceso'
urls = [(root/'private/enlace.txt').read_text().strip()]
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path='/usr/bin/chromium', headless=True, args=['--no-sandbox'])
    for base in urls:
        context = browser.new_context(viewport={'width':390, 'height':844})
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        response = page.goto(base+'/login', wait_until='networkidle', timeout=60000)
        assert response.status == 200, f'Acceso inicial: HTTP {response.status}'
        page.locator('input[name=password]').fill(password)
        page.get_by_role('button', name='Entrar al panel').click()
        page.wait_for_selector('.bot-item', timeout=60000)
        expected_ids = list(catalog.visible_bots())
        assert page.locator('.bot-item').count() == len(expected_ids)
        for label in ('Comentarios negativos', 'Conspiración · The People’s Voice', 'Noticias locales', 'Publicación cada 10 minutos'):
            page.get_by_role('button', name=label, exact=False).wait_for(timeout=30000)
        expect(page.locator('#published-today')).to_have_text(re.compile(r'^\d+$'), timeout=30000)
        page.get_by_role('button', name='Publicación cada 10 minutos', exact=False).click()
        page.get_by_role('button', name='Cuentas', exact=True).click()
        page.locator('#accounts-form').wait_for(timeout=30000)
        assert 'renovar la sesión' in page.locator('#accounts-note').inner_text()
        assert page.locator('[data-account-email]').count() == 1
        assert page.locator('[data-account-password]').input_value() == ''
        assert page.locator('[data-account-password]').get_attribute('type') == 'password'
        page.get_by_role('button', name='Comentarios negativos', exact=False).click()
        page.locator('[data-account-email]').nth(1).wait_for(timeout=30000)
        assert all(value == '' for value in page.locator('[data-account-password]').evaluate_all('(inputs) => inputs.map(input => input.value)'))
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Desbordamiento horizontal en móvil'
        stats = page.evaluate("async () => (await fetch('/api/publication-stats')).json()")
        assert stats['bot'] == 'bot_publica_10min'
        print('Publicador: ' + json.dumps(stats, ensure_ascii=False), flush=True)
        page.get_by_role('button', name='Ajustes y acceso').click()
        page.locator('#moderation-status').filter(has_text='Moderación configurada').wait_for(timeout=30000)
        assert not errors, errors
        page.get_by_role('button', name='Cerrar sesión').click()
        page.wait_for_url('**/login', timeout=30000)
        assert page.locator('input[name=password]').count() == 1
        print(base + ': acceso, catálogo, contadores, editor de cuentas, ajustes y logout verificados en navegador móvil.', flush=True)
        context.close()
    browser.close()
