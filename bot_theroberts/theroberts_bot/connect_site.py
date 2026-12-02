#!/usr/bin/env python3
"""Connect using an interactive browser session, without printing credentials."""
import json
import os
import shutil
import sys
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parent


def save_private(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(descriptor, 0o600)
    with os.fdopen(descriptor, "w") as file:
        json.dump(value, file, indent=2)
        file.write("\n")


def main():
    if sys.platform.startswith("linux") and not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        print("Ejecuta este comando desde una terminal de tu escritorio con acceso gráfico.")
        print("Esta conexión necesita mostrar el navegador para que inicies sesión.")
        return 2
    node = shutil.which("node")
    if node:
        os.environ.setdefault("PLAYWRIGHT_NODEJS_PATH", node)
    from playwright.sync_api import sync_playwright
    values = dotenv_values(ROOT / ".env")
    base = (values.get("THEROBERTS_BASE_URL") or "https://theroberts.io").rstrip("/")
    login_path = values.get("THEROBERTS_LOGIN_PATH") or "/dashboard/login"
    if urlparse(base).scheme != "https" or not login_path.startswith("/") or login_path.startswith("//"):
        raise ValueError("Configura una dirección HTTPS válida del sitio")
    with sync_playwright() as playwright:
        executable = shutil.which("chromium") or shutil.which("google-chrome")
        options = {"headless": False}
        if executable:
            options["executable_path"] = executable
        browser = playwright.chromium.launch(**options)
        context = browser.new_context()
        page = context.new_page()
        try:
            page.goto(base + login_path, wait_until="domcontentloaded", timeout=45000)
            print("Inicia sesión manualmente en la ventana abierta. No se imprime ni se guarda lo que escribas.")
            print("La sesión autenticada se guardará en un archivo privado para conectar el bot.")
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline:
                if page.is_closed():
                    raise ValueError("La ventana se cerró antes de confirmar el acceso")
                current = urlparse(page.url)
                if current.netloc == urlparse(base).netloc and current.path.startswith("/dashboard") and "/login" not in current.path:
                    if page.locator('input[name="password"]').count() == 0:
                        break
                page.wait_for_timeout(1000)
            else:
                raise ValueError("No se confirmó una sesión en diez minutos")
            cookies = context.cookies(base)
            if not cookies:
                raise ValueError("El navegador no proporcionó cookies del sitio")
            session_path = ROOT / "data" / "browser-session.json"
            save_private(session_path, {"base_url": base, "dashboard_path": current.path, "cookies": cookies})
            contract = {"dashboard_path": current.path, "forms": []}
            visited = set()
            queue = [page.url]
            # Read only: inspect forms, never submit article creation or edit actions.
            while queue and len(visited) < 8:
                url = queue.pop(0)
                if url in visited:
                    continue
                visited.add(url)
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                soup = BeautifulSoup(page.content(), "html.parser")
                for form in soup.find_all("form"):
                    fields = []
                    for element in form.find_all(["input", "select", "textarea"]):
                        name = element.get("name")
                        if not name:
                            continue
                        field = {"name": name, "type": element.get("type", element.name), "required": element.has_attr("required")}
                        if element.name == "select":
                            field["options"] = [{"value": o.get("value", ""), "label": o.get_text(" ", strip=True)} for o in element.find_all("option")]
                        fields.append(field)
                    contract["forms"].append({"page": urlparse(page.url).path,
                        "action": urlparse(urljoin(page.url, form.get("action") or page.url)).path,
                        "method": form.get("method", "get").lower(), "enctype": form.get("enctype", ""), "fields": fields})
                for anchor in soup.find_all("a", href=True):
                    target = urljoin(page.url, anchor["href"])
                    parsed = urlparse(target)
                    if parsed.netloc == urlparse(base).netloc and parsed.path.startswith("/dashboard") and "article" in parsed.path and not any(s in parsed.path for s in ("delete", "remove", "logout")):
                        queue.append(target)
            save_private(ROOT / "data" / "website-contract.json", contract)
            set_key(ROOT / ".env", "THEROBERTS_AUTH", "browser-session")
            set_key(ROOT / ".env", "THEROBERTS_SESSION_PATH", str(session_path))
            os.chmod(ROOT / ".env", 0o600)
            print("Sesión conectada. Guardado el contrato de formularios para configurar la publicación.")
            print("Todavía no se ha enviado ningún artículo al sitio.")
            return 0
        finally:
            context.close()
            browser.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        # Browser error messages can include entered values; do not print them.
        print("No se completó la conexión:", type(error).__name__)
        raise SystemExit(2)
