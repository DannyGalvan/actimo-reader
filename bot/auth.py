"""
auth.py — Login flow para Actimo.

Estrategia:
  1. Intenta reutilizar sesion guardada en session/state.json (cookies+localStorage).
  2. Si no existe o expiro, ejecuta login completo: telefono + OTP.
  3. El OTP se lee desde STDIN (el usuario lo escribe en la consola).
  4. Tras login exitoso guarda la sesion para ejecuciones futuras.
"""

import asyncio
import json
import os
import re
from playwright.async_api import Browser, BrowserContext, Page

from bot.logger import get_logger

logger = get_logger("auth")

SESSION_DIR  = os.path.join(os.path.dirname(__file__), "..", "session")
SESSION_FILE = os.path.join(SESSION_DIR, "state.json")


# ---------------------------------------------------------------------------
# Entrada publica
# ---------------------------------------------------------------------------

async def ensure_logged_in(browser: Browser, config: dict) -> BrowserContext:
    """Devuelve un BrowserContext autenticado."""
    os.makedirs(SESSION_DIR, exist_ok=True)

    if os.path.exists(SESSION_FILE):
        logger.info("Sesion guardada encontrada — intentando reutilizar.")
        ctx = await browser.new_context(storage_state=SESSION_FILE)
        page = await ctx.new_page()
        try:
            await page.goto(config["actimo_url"], timeout=30_000)
            # Angular apps never reach "networkidle" due to background polling.
            # Use domcontentloaded + wait_for_function instead.
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=10_000)
            except Exception:
                pass  # Continuar aunque timeout — la pagina puede igual estar lista

            if await _is_logged_in(page):
                logger.info("Sesion valida. Sin necesidad de login.")
                await page.close()
                return ctx

            logger.info("Sesion no valida tras carga — iniciando login.")
        except Exception as exc:
            logger.warning(f"Verificacion de sesion fallo: {exc}")
        await page.close()
        await ctx.close()
        logger.info("Iniciando login completo.")

    # Fallback opcional: bootstrap de sesion con cookies definidas en config.
    cookies = _get_config_cookies(config)
    if cookies:
        logger.info("Cookies en config detectadas — intentando reutilizar sesion por cookies.")
        ctx = await browser.new_context()
        try:
            await ctx.add_cookies(cookies)
            page = await ctx.new_page()
            await page.goto(config["actimo_url"], timeout=20_000)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=8_000)
            except Exception:
                pass
            if await _is_logged_in(page):
                logger.info("Sesion valida por cookies de config.")
                await _save_session(ctx)
                await page.close()
                return ctx
            await page.close()
        except Exception as exc:
            logger.warning(f"Verificacion por cookies fallo: {exc}")
        await ctx.close()

    return await _full_login(browser, config)


# ---------------------------------------------------------------------------
# Flujo de login
# ---------------------------------------------------------------------------

async def _full_login(browser: Browser, config: dict) -> BrowserContext:
    ctx  = await browser.new_context()
    page = await ctx.new_page()

    logger.info(f"Navegando a {config['actimo_url']}")
    await page.goto(config["actimo_url"], timeout=30_000)
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=10_000)
    except Exception:
        pass
    await _dismiss_cookie_banner(page)

    if await _is_logged_in(page):
        logger.info("Ya esta logueado.")
        await _save_session(ctx)
        await page.close()
        return ctx

    # Paso 1: ingresar telefono
    logger.info("Ingresando numero de telefono...")
    await _enter_phone(page, config)

    # Paso 2/3/4: leer OTP, enviarlo y validar login (con reintento)
    for attempt in range(1, 4):
        print("\n" + "="*50)
        print(f"  SMS enviado a {config['phone']}")
        print(f"  Ingresa el codigo de 4 digitos recibido (intento {attempt}/3):")
        print("="*50)
        otp = await asyncio.get_event_loop().run_in_executor(None, lambda: input("  Codigo OTP: ").strip())

        logger.info(f"Ingresando codigo OTP (intento {attempt}/3)...")
        await _enter_otp(page, otp)

        if await _wait_for_login_success(page):
            break

        msg = await _extract_ui_error(page)
        if attempt >= 3:
            raise RuntimeError(f"No se pudo validar OTP tras 3 intentos. Detalle UI: {msg}")
        logger.warning(f"OTP no validado. Detalle UI: {msg}. Reintentando...")

    logger.info("Login exitoso.")
    await _save_session(ctx)
    await page.close()
    return ctx


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _enter_phone(page: Page, config: dict) -> None:
    raw_phone = str(config.get("phone", "")).strip()
    country_code = str(config.get("country_code", "+502")).strip()
    digits_only = "".join(ch for ch in raw_phone if ch.isdigit())
    country_digits = "".join(ch for ch in country_code if ch.isdigit())

    if not digits_only:
        raise RuntimeError("config.phone esta vacio. Define el numero en config.json")

    phone_input = page.locator(
        "input[type='tel'], "
        "input[placeholder*='telefono' i], "
        "input[placeholder*='teléfono' i], "
        "input[placeholder*='número' i], "
        "input[name='notASearchField'], "
        "input[name='\"notASearchField\"'], "
        "input[name='”notASearchField”']"
    ).first
    await phone_input.wait_for(timeout=20_000)
    await phone_input.click()

    # Construir candidatos: E.164 correcto primero, luego locales/alternos.
    local_digits = digits_only
    if country_digits and digits_only.startswith(country_digits):
        local_digits = digits_only[len(country_digits):]
    
    e164_format = f"+{country_digits}{local_digits}"
    candidates = [e164_format, f"+{digits_only}", local_digits, digits_only, raw_phone]
    candidates = [c for c in candidates if c]

    # Intentar cada formato hasta uno sea aceptado (sin error de validación).
    for attempt, candidate in enumerate(candidates, 1):
        logger.info(f"Intento ingreso teléfono {attempt}/{len(candidates)}: {candidate}")
        await phone_input.fill(candidate)
        await page.keyboard.press("Tab")
        await asyncio.sleep(0.3)
        
        # Revisar si hay error de validación de teléfono.
        err = await _extract_ui_error(page)
        if "válido" not in err.lower() and "teléfono" not in err.lower():
            logger.info(f"Formato aceptado: {candidate}")
            break
        else:
            logger.warning(f"Formato rechazado: {err}. Probando siguiente...")
            await phone_input.fill("")

    send_btn = page.get_by_role(
        "button",
        name=re.compile(r"(env[ií]ame|enviar|continuar|c[oó]digo)", re.IGNORECASE),
    ).first
    await send_btn.wait_for(timeout=20_000)
    await send_btn.click()

    await _wait_for_otp_screen(page)
    logger.info(f"Solicitud OTP enviada a {config['phone']}")


async def _wait_for_otp_screen(page: Page) -> None:
    otp_locators = [
        "input[maxlength='1']",
        "input[autocomplete='one-time-code']",
        "input[name='otp']",
        "text=Ingresa el codigo",
        "text=Ingresa el código",
        "text=Codigo de verificacion",
        "text=Código de verificación",
    ]
    for selector in otp_locators:
        try:
            await page.wait_for_selector(selector, timeout=5_000)
            return
        except Exception:
            continue

    ui_error = await _extract_ui_error(page)
    if ui_error:
        raise RuntimeError(f"No aparecio OTP y la web mostro: {ui_error}")

    raise RuntimeError(
        "No aparecio la pantalla de OTP. Verifica el numero, el selector del boton de envio o si la web muestra un error."
    )


async def _enter_otp(page: Page, otp: str) -> None:
    otp = otp.strip()[:4]

    # Estrategia A: 4 inputs individuales
    try:
        boxes = page.locator("input[maxlength='1']")
        if await boxes.count() >= 4:
            for i, digit in enumerate(otp):
                await boxes.nth(i).fill(digit)
                await asyncio.sleep(0.15)
            await _submit_otp(page)
            return
    except Exception:
        pass

    # Estrategia B: input unico OTP
    try:
        single = page.locator("input[autocomplete='one-time-code'], input[name='otp']").first
        await single.fill(otp)
        await _submit_otp(page)
        return
    except Exception:
        pass

    # Estrategia C: teclado
    await page.keyboard.type(otp, delay=150)
    await _submit_otp(page)


async def _submit_otp(page: Page) -> None:
    submit = page.get_by_role(
        "button",
        name=re.compile(r"(continuar|verificar|confirmar|ingresar|enviar|validar)", re.IGNORECASE),
    ).first
    try:
        await submit.wait_for(timeout=2_000)
        await submit.click()
        return
    except Exception:
        pass
    await page.keyboard.press("Enter")


async def _wait_for_login_success(page: Page) -> bool:
    try:
        await page.wait_for_url("**/c/**", timeout=15_000)
        return True
    except Exception:
        pass
    try:
        await page.wait_for_function(
            """() => {
                if (window.location.href.includes('/c/')) return true;
                const body = document.body ? document.body.innerText : '';
                return (
                    body.includes('Noticias') ||
                    body.includes('Ir a Página Principal') ||
                    body.includes('Grupo DISRESA') ||
                    !!document.querySelector('ao-sidebar-content, ao-viewer-shell')
                );
            }""",
            timeout=15_000,
        )
        return True
    except Exception:
        return False


async def _extract_ui_error(page: Page) -> str:
    css_groups = [
        "[role='alert']",
        ".error",
        ".invalid-feedback",
        ".mat-error",
        ".toast-message",
        ".ao-login-auth__error",
        ".ao-login-auth__header__attempts-remaining",
    ]
    for css in css_groups:
        group = page.locator(css)
        count = await group.count()
        for idx in range(min(count, 4)):
            text = (await group.nth(idx).inner_text()).strip()
            if text:
                return text[:240]

    text_candidates = page.get_by_text(
        re.compile(r"(invalido|inválido|incorrecto|error|expirad|intenta|bloquead|demasiados)", re.IGNORECASE)
    )
    text_count = await text_candidates.count()
    for idx in range(min(text_count, 4)):
        text = (await text_candidates.nth(idx).inner_text()).strip()
        if text:
            return text[:240]

    return "sin mensaje visible"


async def _dismiss_cookie_banner(page: Page) -> None:
    # Onetrust puede cubrir el formulario y bloquear clicks.
    selectors = [
        "#onetrust-accept-btn-handler",
        "button:has-text('Accept All Cookies')",
        "button:has-text('Aceptar')",
        "button:has-text('Accept')",
        "#onetrust-close-btn-container button",
    ]
    for selector in selectors:
        btn = page.locator(selector).first
        try:
            await btn.wait_for(timeout=1_500)
            await btn.click()
            await page.wait_for_timeout(250)
            return
        except Exception:
            continue


async def _save_session(ctx: BrowserContext) -> None:
    os.makedirs(SESSION_DIR, exist_ok=True)
    await ctx.storage_state(path=SESSION_FILE)
    logger.info(f"Sesion guardada en {SESSION_FILE}")


async def _is_logged_in(page: Page) -> bool:
    """Detecta sesion activa por URL o por marcadores DOM conocidos (logica OR)."""
    try:
        # Si la URL ya tiene /c/ estamos dentro de la app autenticada.
        if "/c/" in page.url:
            return True
    except Exception:
        pass

    try:
        await page.wait_for_function(
            """() => {
                if (window.location.href.includes('/c/')) return true;
                const body = document.body ? document.body.innerText : '';
                return (
                    body.includes('Noticias') ||
                    body.includes('Ir a Página Principal') ||
                    body.includes('Grupo DISRESA') ||
                    !!document.querySelector('ao-sidebar-content, ao-viewer-shell')
                );
            }""",
            timeout=8_000,
        )
        return True
    except Exception:
        return False


def clear_session() -> None:
    if os.path.exists(SESSION_FILE):
        os.remove(SESSION_FILE)
        logger.info("Sesion eliminada.")


def _get_config_cookies(config: dict) -> list[dict]:
    """Parse cookies from config.session_cookies into Playwright add_cookies format."""
    raw = config.get("session_cookies", [])
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return []
        try:
            raw = json.loads(raw)
        except Exception:
            logger.warning("session_cookies no es JSON valido. Se ignorara.")
            return []

    if not isinstance(raw, list):
        return []

    actimo_url = str(config.get("actimo_url", "")).strip()
    cookies: list[dict] = []

    for item in raw:
        if not isinstance(item, dict):
            continue

        name = str(item.get("name", "")).strip()
        value = str(item.get("value", ""))
        if not name:
            continue

        cookie: dict = {"name": name, "value": value}

        url = item.get("url")
        domain = item.get("domain")
        path = item.get("path", "/")

        if url:
            cookie["url"] = str(url)
        elif domain:
            cookie["domain"] = str(domain)
            cookie["path"] = str(path)
        elif actimo_url:
            cookie["url"] = actimo_url
        else:
            # Sin url o domain no se puede agregar cookie en Playwright.
            continue

        if "httpOnly" in item:
            cookie["httpOnly"] = bool(item.get("httpOnly"))
        if "secure" in item:
            cookie["secure"] = bool(item.get("secure"))
        if "sameSite" in item:
            same_site = str(item.get("sameSite") or "").capitalize()
            if same_site in {"Strict", "Lax", "None"}:
                cookie["sameSite"] = same_site
        if "expires" in item:
            try:
                cookie["expires"] = int(float(item.get("expires")))
            except Exception:
                pass

        cookies.append(cookie)

    return cookies
