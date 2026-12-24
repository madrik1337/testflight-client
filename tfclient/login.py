"""Interactive Apple ID login. Password and 2FA code are typed here and never saved."""
import asyncio
import getpass
import json
import os
import plistlib
import re
import secrets
import sys
import time
from pathlib import Path

from apple_auth import Device, StoreClient, TestFlightClient

from .catalog import latest_build
from .config import Config
from .errors import describe
from .tools import TestFlight

MODEL, MACOS, BUILD = "Mac15,8", "26.4.1", "25E253"
AGENT = "akd/1.0 CFNetwork/3860.500.112 Darwin/25.4.0"
HEADERS = {
    "User-Agent": f"Oasis/4.1.0 OasisBuild/587.3 (Macintosh; OS X {MACOS}; {BUILD}) "
                  "AppleWebKit/1624.1.16.11.4 AMS/1 (dt:1) TSE/0",
    "X-Apple-Device-Model": MODEL,
    "X-Apple-TA-Device": "MacFamily20,1 iPad14,5",
    "X-Apple-TestFlight-iOS": "1",
    "X-Apple-Rosetta-Available": "0",
}

# Native login: how the TestFlight app itself signs in to the Store.
NATIVE_MODEL = "Mac16,12"
NATIVE_SYSTEM = "(Macintosh; OS X 27.2; 26B123) AppleWebKit/2625.2.8.11.9 AMS/1 (dt:1)"
NATIVE_STORE_AGENT = f"MacAppStore/3.0 com.apple.TestFlight/4.4.0 {NATIVE_SYSTEM}"
NATIVE_HEADERS = {
    "User-Agent": f"MacAppStore/3.0 OasisBuild/692.1 Oasis/4.4.0 {NATIVE_SYSTEM} TSE/0",
    "X-Apple-Device-Model": NATIVE_MODEL,
}


def write_private(path: Path, data: bytes) -> None:
    temp = path.with_suffix(".new")
    temp.unlink(missing_ok=True)
    with open(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(data)
    os.replace(temp, path)


def store_login(device, email, password):
    """Reuse the account token of a recent login; send the password only if that fails."""
    if device.session is not None:
        try:
            return device.login_store_with_pet(email=email, account=device.session)
        except Exception as ex:
            print(f"Saved login is not usable ({describe(ex)}), signing in again.")
    account = device.login(email=email, password=password)
    return device.login_store_with_pet(email=email, account=account)


def contexts(context):
    """Ways to present the same login, most likely first. "useAmd" is our own mark."""
    headers = context["headers"]
    region = headers["X-Apple-Store-Front"].split("-")[0]
    current = headers["User-Agent"].replace("Oasis/4.1.0 OasisBuild/587.3", "Oasis/4.4.0 OasisBuild/692.1")
    yield "device code", {**context, "useAmd": True}
    yield "device code, 4.4.0", {**context, "useAmd": True, "headers": {**headers, "User-Agent": current}}
    yield "device code, iOS storefront", {
        **context, "useAmd": True, "headers": {**headers, "X-Apple-Store-Front": f"{region}-16,29"}}
    yield "plain", context


def native_contexts(context):
    yield "native", context


def device_code(config, context) -> dict:
    """One-time X-Apple-AMD code of the same virtual Mac that signed in to the Store."""
    client = StoreClient(config.data / "mac-device" / "store", "macos_accounts")
    try:
        headers = client.headers()
    finally:
        client.close()
    if headers["X-Apple-AMD-M"] != context["headers"]["X-Apple-AMD-M"]:
        raise RuntimeError("device code belongs to another device")
    return {"X-Apple-AMD": headers["X-Apple-AMD"]}


def connect(config, context):
    extra = {"headers": device_code(config, context)} if context.get("useAmd") else {}
    return TestFlightClient.from_store_cookies(json.dumps(context).encode(), **extra)


def save_session(config, client) -> None:
    fresh = config.session.with_suffix(".new")
    fresh.unlink(missing_ok=True)
    client.save(fresh)
    os.replace(fresh, config.session)


def renew(config) -> None:
    """New TestFlight session from the saved Store cookies. Called when TestFlight rejects the old one."""
    save_session(config, connect(config, json.loads(config.context.read_text())))


def cookie_report(cookies, now):
    """Names and scopes only, account numbers masked. Safe to share."""
    for cookie in cookies:
        name = re.sub(r"\d{5,}", "<id>", cookie["name"])
        state = "expired" if cookie["expires"] and cookie["expires"] <= now else "valid"
        scope = "host-only" if cookie["host_only"] else "shared"
        yield f"  {name}: {cookie['domain']}{cookie['path']} {scope} {state}"


def open_session(context, cookies, attempt, pause=2, variants=contexts):
    now, errors = time.time(), []
    for name, variant in variants(context):
        try:
            return attempt(variant), variant
        except Exception as ex:
            errors.append(f"  {name}: {describe(ex)}")
            time.sleep(pause)
    raise LoginRejected("\n".join(
        ["TestFlight did not accept the Store login.", "Attempts:", *errors,
         f"Storefront: {context['headers'].get('X-Apple-Store-Front')}",
         "Cookies (no values, safe to share):", *(list(cookie_report(cookies, now)) or ["  none"])]))


class LoginRejected(Exception):
    """Carries a multi-line report that is printed as is."""


def ask_code():
    """Apple gives the same answer to a wrong password and to a missing code, so let the user tell."""
    while True:
        code = "".join(input("Code from Apple (just press Enter if none came): ").split())
        if not code:
            raise RuntimeError("Native Store login rejected: no code came, check the Apple ID and password")
        if re.fullmatch(r"[0-9]{6}", code):
            return code
        print("The code has six digits.")


def native_login(config, email, password, hardware):
    """Password and 2FA go straight to the Store, like in the TestFlight app."""
    store = StoreClient(config.data / "native-store", "macos_accounts", user_agent=NATIVE_STORE_AGENT,
                        headers={"X-Apple-Product-Type": NATIVE_MODEL})
    try:
        session = store.login(email=email, password=password, two_factor=ask_code)
    finally:
        store.close()
    context = json.loads(session.testflight_context(hardware, NATIVE_HEADERS))
    cookies = plistlib.loads(session.plist())["cookies"]
    return open_session(context, cookies, lambda variant: connect(config, variant), variants=native_contexts)


def legacy_login(config, email, password, hardware):
    """System account login first, then its token is exchanged for a Store session."""
    with Device.mac(config.data / "mac-device", model=MODEL, macos=MACOS, build=BUILD,
                    user_agent=AGENT) as device:
        store = store_login(device, email, password)
        context = json.loads(store.testflight_context(hardware, HEADERS))
        cookies = plistlib.loads(store.plist())["cookies"]
    return open_session(context, cookies, lambda variant: connect(config, variant))


def sign_in(config, email, password, hardware):
    try:
        return native_login(config, email, password, hardware)
    except LoginRejected as ex:
        reason = str(ex)
    except Exception as ex:
        reason = describe(ex)
        if "Native Store login rejected" in reason:
            raise  # Wrong password or code: a second attempt only risks a lock.
    print(f"Native login failed: {reason}\nTrying the old way, it needs a new code.")
    return legacy_login(config, email, password, hardware)


def main() -> None:
    config = Config.from_env()
    identity = config.data / "device-id"
    if not identity.exists():
        write_private(identity, secrets.token_hex(20).encode())
    hardware = bytes.fromhex(identity.read_text())

    email = input("Apple ID: ").strip()
    password = getpass.getpass("Apple ID password: ")
    client, context = sign_in(config, email, password, hardware)
    write_private(config.context, json.dumps(context).encode())
    save_session(config, client)
    print("Login saved. Checking TestFlight...")
    catalog = asyncio.run(TestFlight(config).catalog())
    print(latest_build(catalog, config.app_id, config.bundle).caption())


if __name__ == "__main__":
    try:
        renew(Config.from_env()) if sys.argv[1:] == ["--renew"] else main()
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nCancelled")
    except LoginRejected as ex:
        raise SystemExit(f"Login failed: {ex}")
    except Exception as ex:
        raise SystemExit(f"Login failed: {describe(ex)}")
