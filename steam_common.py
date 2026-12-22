"""Shared code of the SteamPlaytime scripts.

There is nothing to edit in here: all settings belong in steam_config.json
next to this file. See steam_config.example.json and the README.
"""
import base64
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import unquote

import requests

# ==========================================
# CONFIGURATION
# ==========================================
CONFIG_FILE = Path(__file__).resolve().parent / "steam_config.json"

# These options have no default and must be set in steam_config.json.
REQUIRED = ("child_steam_id", "ha_token", "ha_notify_service")

# Used for every other option that is missing in steam_config.json.
DEFAULTS = {
    "language": "en",
    "cookie_file": "/config/steam-auth/steam-state.json",
    "ha_url": "http://127.0.0.1:58123",
    "success_messages": True,
    "login_refresh_url": "http://127.0.0.1:8099/api/steam/login",
    "login_refresh_timeout": 360,
    "login_retry_wait_seconds": 5,
    "max_login_refresh_attempts": 1,
}

# Filled by load_config().
CONFIG = dict(DEFAULTS)

# ==========================================
# MESSAGES
# ==========================================
TEXTS = {
    "en": {
        "title_error": "⚠️ Steam Error",
        "title_today": "✅ Steam Update",
        "title_week": "✅ Steam Weekly Schedule",

        "config_missing": "Configuration file not found: {path}\n"
                          "Copy steam_config.example.json to steam_config.json and enter your values.",
        "config_unreadable": "Configuration file {path} is not valid: {error}",
        "config_problems": "Please check {path}:",
        "config_required": "• \"{key}\" is not set.",
        "config_unknown": "• \"{key}\" is not a known option.",
        "config_wrong_value": "• \"{key}\" has a wrong value, expected is e.g. {example}",

        "today_usage": "Missing start and end time (example: '11:30' '23:00').",
        "today_done": "Temporary playtime window for today ({start} - {end}) was set successfully.",
        "week_usage": "Invalid number of arguments. Expected groups of 3: days start end.\n"
                      "Example: `Sun-Thu 09:00 20:30 Fri-Sat 09:00 22:30`",
        "week_unknown_day": "Unknown weekday: {day}",
        "week_done": "The following weekly schedule was set:\n{rules}\nUnspecified days remain fully blocked.",
        "time_invalid": "Invalid time format: {start} - {end}",

        "notification_failed": "The notification could not be sent to Home Assistant ({reason}).",
        "refresh_started": "Steam authentication failed. Starting automatic browser cookie refresh and retrying...",
        "refresh_unreachable": "Could not call Steam login refresh endpoint: {error}",
        "refresh_failed": "Steam login refresh failed ({status}): {detail}",

        "cookie_file_missing": "Cookie file not found: {path}",
        "cookie_file_invalid": "Cookie file is not valid JSON: {path}",
        "cookie_missing": "steamLoginSecure is missing in {path}",
        "token_unreadable": "Token in steamLoginSecure is not readable.",
        "token_expired": "Token in steamLoginSecure has expired.",

        "http_error": "{step}: HTTP error {status} ({info})",
        "no_json": "{step}: Steam did not return JSON (HTTP {status}, {info})",
        "page_title": "title: {title}",
        "empty_response": "empty response",
        "no_settings": "JSON response did not contain a 'settings' field.",
        "save_rejected": "SetParentalSettings was rejected (status {status}): {detail}",
        "save_failed": "Network or authentication error while saving: {error}",
    },
    "de": {
        "title_error": "⚠️ Steam Fehler",
        "title_today": "✅ Steam Update",
        "title_week": "✅ Steam Wochenplan",

        "config_missing": "Konfigurationsdatei nicht gefunden: {path}\n"
                          "Kopiere steam_config.example.json nach steam_config.json und trage deine Werte ein.",
        "config_unreadable": "Konfigurationsdatei {path} ist ungültig: {error}",
        "config_problems": "Bitte prüfe {path}:",
        "config_required": "• \"{key}\" ist nicht gesetzt.",
        "config_unknown": "• \"{key}\" ist keine bekannte Option.",
        "config_wrong_value": "• \"{key}\" hat einen falschen Wert, erwartet wird z. B. {example}",

        "today_usage": "Start- und Endzeit fehlen (Beispiel: '11:30' '23:00').",
        "today_done": "Temporäres Zeitfenster für heute ({start} - {end}) erfolgreich gesetzt.",
        "week_usage": "Ungültige Anzahl an Argumenten. Erwartet werden immer 3er-Gruppen: Tage Start Ende.\n"
                      "Beispiel: `So-Do 09:00 20:30 Fr-Sa 09:00 22:30`",
        "week_unknown_day": "Unbekannter Wochentag: {day}",
        "week_done": "Folgender Wochenplan wurde gesetzt:\n{rules}\nNicht angegebene Tage bleiben komplett gesperrt.",
        "time_invalid": "Ungültiges Zeitformat: {start} - {end}",

        "notification_failed": "Die Benachrichtigung konnte nicht an Home Assistant gesendet werden ({reason}).",
        "refresh_started": "Steam-Authentifizierung fehlgeschlagen. Starte automatische "
                           "Browser-Cookie-Aktualisierung und versuche es erneut...",
        "refresh_unreachable": "Login-Refresh-Endpunkt konnte nicht aufgerufen werden: {error}",
        "refresh_failed": "Steam-Login-Refresh fehlgeschlagen ({status}): {detail}",

        "cookie_file_missing": "Cookie-Datei nicht gefunden: {path}",
        "cookie_file_invalid": "Cookie-Datei ist kein gültiges JSON: {path}",
        "cookie_missing": "steamLoginSecure fehlt in {path}",
        "token_unreadable": "Token in steamLoginSecure ist nicht lesbar.",
        "token_expired": "Token in steamLoginSecure ist abgelaufen.",

        "http_error": "{step}: HTTP-Fehler {status} ({info})",
        "no_json": "{step}: Steam lieferte kein JSON (HTTP {status}, {info})",
        "page_title": "Titel: {title}",
        "empty_response": "leere Antwort",
        "no_settings": "JSON-Antwort enthielt kein 'settings'-Feld.",
        "save_rejected": "SetParentalSettings abgelehnt (Status {status}): {detail}",
        "save_failed": "Netzwerk- oder Authentifizierungsfehler beim Speichern: {error}",
    },
}


class InputError(Exception):
    """Wrong configuration or arguments. The message is shown to the user as it is."""


def text(key, /, **values):
    """Return a message in the configured language."""
    return TEXTS[CONFIG["language"]][key].format(**values)


def load_config():
    """Fill CONFIG from steam_config.json and report all problems at once."""
    try:
        values = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise InputError(text("config_missing", path=CONFIG_FILE)) from None
    except (OSError, ValueError) as e:
        raise InputError(text("config_unreadable", path=CONFIG_FILE, error=e)) from None
    if not isinstance(values, dict):
        raise InputError(text("config_unreadable", path=CONFIG_FILE, error="{...} expected"))

    # "language" comes first in DEFAULTS, so the problems are already reported in that language.
    problems = []
    for key, default in DEFAULTS.items():
        value = values.get(key, default)
        valid = type(value) is type(default)
        example = json.dumps(default)
        if key == "language":
            valid = valid and value in TEXTS
            example = " / ".join(json.dumps(language) for language in TEXTS)
        elif isinstance(default, int):
            valid = valid and value >= 0

        if valid:
            CONFIG[key] = value
        else:
            problems.append(text("config_wrong_value", key=key, example=example))

    for key in REQUIRED:
        value = str(values.get(key) or "").strip()
        if value and not re.match(r"(notify/)?YOUR_", value):
            CONFIG[key] = value
        else:
            problems.append(text("config_required", key=key))

    for key in values:
        if key not in DEFAULTS and key not in REQUIRED:
            problems.append(text("config_unknown", key=key))

    if problems:
        raise InputError("\n".join([text("config_problems", path=CONFIG_FILE), *problems]))


# ==========================================
# NOTIFICATIONS
# ==========================================
def send_notification(title_key, message):
    if "ha_token" not in CONFIG or "ha_notify_service" not in CONFIG:
        return  # The configuration is incomplete, the message is only printed.

    try:
        response = requests.post(
            f"{CONFIG['ha_url'].rstrip('/')}/api/services/{CONFIG['ha_notify_service']}",
            headers={"Authorization": f"Bearer {CONFIG['ha_token']}"},
            json={"message": f"{text(title_key)}:\n{message}"},
            timeout=5,
        )
        response.raise_for_status()
    except Exception as e:
        # Only print the kind of error: some messages of requests contain the token.
        status = getattr(getattr(e, "response", None), "status_code", None)
        reason = f"HTTP {status}" if status else type(e).__name__
        print(text("notification_failed", reason=reason), file=sys.stderr)


def notify(title_key, message):
    """Print a message and send it to Home Assistant, unless success_messages is false."""
    print(message)
    if CONFIG["success_messages"]:
        send_notification(title_key, message)


def notify_error(message):
    """Print an error and always send it to Home Assistant."""
    # Connection errors of requests contain the whole URL, including the access token.
    message = re.sub(r"access_token=[\w.%-]+", "access_token=***", message)
    print(message, file=sys.stderr)
    send_notification("title_error", message)


# ==========================================
# STEAM LOGIN
# ==========================================
def refresh_cookies():
    """Let the auth container log in to Steam again and write a new cookie file."""
    try:
        response = requests.post(CONFIG["login_refresh_url"], timeout=CONFIG["login_refresh_timeout"])
    except Exception as e:
        raise RuntimeError(text("refresh_unreachable", error=e)) from None

    if response.status_code >= 400:
        detail = response.text
        try:
            answer = response.json()
            detail = answer.get("detail") or answer.get("message") or detail
        except Exception:
            pass
        raise RuntimeError(text("refresh_failed", status=response.status_code, detail=detail))


def get_access_token():
    """Read the access token for the Steam API from the cookie file.

    The cookie steamLoginSecure has the form "<steamid>||<jwt>", and the JWT is
    a valid access token. No other cookie is needed.
    """
    path = Path(CONFIG["cookie_file"])
    try:
        cookies = json.loads(path.read_text(encoding="utf-8")).get("cookies", [])
    except FileNotFoundError:
        raise RuntimeError(text("cookie_file_missing", path=path)) from None
    except ValueError:
        raise RuntimeError(text("cookie_file_invalid", path=path)) from None

    for cookie in cookies:
        if cookie.get("name") == "steamLoginSecure" and "store.steampowered.com" in cookie.get("domain", ""):
            value = cookie.get("value")
            break
    else:
        value = None
    if not value:
        raise RuntimeError(text("cookie_missing", path=path))

    try:
        token = unquote(value).split("||", 1)[1]
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        expires = int(json.loads(base64.urlsafe_b64decode(payload))["exp"])
    except (IndexError, KeyError, TypeError, ValueError):
        raise RuntimeError(text("token_unreadable")) from None

    if expires <= time.time() + 60:
        raise RuntimeError(text("token_expired"))
    return token


# ==========================================
# STEAM API
# ==========================================
API_URL = "https://api.steampowered.com/IParentalService"
API_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "https://store.steampowered.com/",
    "Origin": "https://store.steampowered.com",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Dest": "empty",
}


def parse_steam_json(response, step):
    """Return the JSON of a Steam response, or explain what Steam returned instead."""
    # Never show the query string: it contains the access token.
    info = f"URL: {response.url.split('?', 1)[0]}, Content-Type: {response.headers.get('Content-Type', '-')}"
    title = re.search(r"<title[^>]*>(.*?)</title>", response.text, re.I | re.S)
    if title:
        info += ", " + text("page_title", title=" ".join(title.group(1).split())[:100])
    elif not response.text.strip():
        info += ", " + text("empty_response")

    if not response.ok:
        raise RuntimeError(text("http_error", step=step, status=response.status_code, info=info))
    try:
        return response.json()
    except ValueError:
        raise RuntimeError(text("no_json", step=step, status=response.status_code, info=info)) from None


def get_settings(token):
    response = requests.get(
        f"{API_URL}/GetParentalSettings/v1/",
        params={"access_token": token, "steamid": CONFIG["child_steam_id"]},
        headers=API_HEADERS,
        timeout=10,
    )
    settings = parse_steam_json(response, "GetParentalSettings").get("response", {}).get("settings")
    if not settings:
        raise RuntimeError(text("no_settings"))
    return settings


def save_settings(token, settings):
    response = requests.post(
        f"{API_URL}/SetParentalSettings/v1/",
        params={"access_token": token},
        data={"input_json": json.dumps({"steamid": CONFIG["child_steam_id"], "settings": settings})},
        headers=API_HEADERS,
        timeout=10,
    )
    if response.status_code != 200:
        raise RuntimeError(text("save_rejected", status=response.status_code, detail=response.text))


def update_settings(change, title_key):
    """Load the parental settings of the child, apply change(settings) and save them.

    If anything fails, the cookies are refreshed and everything is tried again.
    """
    attempts_left = CONFIG["max_login_refresh_attempts"]
    while True:
        try:
            token = get_access_token()
            settings = get_settings(token)
            change(settings)
            save_settings(token, settings)
            return
        except Exception:
            if attempts_left <= 0:
                raise
        attempts_left -= 1
        notify(title_key, text("refresh_started"))
        refresh_cookies()
        time.sleep(CONFIG["login_retry_wait_seconds"])


def calculate_mask(start, end):
    """Return the bitmask Steam uses for a time window: one bit per half hour, starting at 00:00."""
    def to_bit(value):
        hours, minutes = map(int, ("23:59" if value == "24:00" else value).split(":"))
        return hours * 2 + (1 if minutes >= 30 else 0)

    try:
        first, last = to_bit(start), to_bit(end)
        if first <= last:
            bits = range(first, last)
        else:  # The window goes past midnight.
            bits = [*range(first, 48), *range(last)]
        return str(sum(1 << bit for bit in bits))
    except ValueError:
        raise InputError(text("time_invalid", start=start, end=end)) from None


# ==========================================
# SCRIPT START
# ==========================================
def run(main):
    """Load the configuration, call main(arguments) and report every error."""
    try:
        load_config()
        main(sys.argv[1:])
    except InputError as e:
        notify_error(str(e))
        sys.exit(1)
    except Exception as e:
        notify_error(text("save_failed", error=e))
        sys.exit(1)
