"""Unit tests for the komuna WZKO HTML parser and HTTP client."""

from __future__ import annotations

from datetime import date
import importlib.util
from pathlib import Path
import sys
import types
from typing import Any

import pytest

_COMPONENT_DIR = (
    Path(__file__).resolve().parents[1] / "custom_components" / "wzkomuna"
)


def _load_module(name: str, file_path: Path):
    pkg_name = "custom_components.wzkomuna"
    if "custom_components" not in sys.modules:
        pkg = types.ModuleType("custom_components")
        pkg.__path__ = [str(_COMPONENT_DIR.parent)]
        sys.modules["custom_components"] = pkg
    if pkg_name not in sys.modules:
        subpkg = types.ModuleType(pkg_name)
        subpkg.__path__ = [str(_COMPONENT_DIR)]
        sys.modules[pkg_name] = subpkg
    full_name = f"{pkg_name}.{name}"
    if full_name in sys.modules:
        return sys.modules[full_name]
    spec = importlib.util.spec_from_file_location(full_name, file_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = mod
    spec.loader.exec_module(mod)
    return mod


_load_module("const", _COMPONENT_DIR / "const.py")
api = _load_module("api", _COMPONENT_DIR / "api.py")


LANDING_HTML = """<!DOCTYPE html>
<html lang="de">
<body>
  <h1 class="text-primary mb-4">Wasserzählerkarte Online | Gemeinde Musterstadt</h1>
  <h4>Abgabezeitraum</h4>
  <p class="mb-4 fs-md">30.11.2026 - 10.01.2027</p>
  <div class="alert alert-danger validation-summary-valid" data-valmsg-summary="true"><ul><li style="display:none"></li></ul></div>
  <form id="js-login" method="post">
    <input id="username" type="text" name="Input.CredentialId" value="">
    <input id="password" type="password" name="Input.Password">
    <button type="submit">Abgabe starten</button>
    <input name="__RequestVerificationToken" type="hidden" value="LOGIN_CSRF_TOKEN_123" />
  </form>
</body>
</html>
"""

LANDING_INVALID_AUTH_HTML = """<!DOCTYPE html>
<html lang="de">
<body>
  <h1 class="text-primary mb-4">Wasserzählerkarte Online | Gemeinde Musterstadt</h1>
  <div class="alert alert-danger validation-summary-errors" data-valmsg-summary="true">
    <ul><li>Zugangsdaten unbekannt.</li></ul>
  </div>
  <form id="js-login" method="post">
    <input name="Input.CredentialId" value="wrong">
    <input name="Input.Password">
    <input name="__RequestVerificationToken" type="hidden" value="RETRY_TOKEN" />
  </form>
</body>
</html>
"""

LANDING_CLOSED_HTML = """<!DOCTYPE html>
<html lang="de">
<body>
  <h1 class="text-primary mb-4">Wasserzählerkarte Online | Gemeinde Musterstadt</h1>
  <h4>Abgabezeitraum</h4>
  <p class="mb-4 fs-md">30.11.2026 - 10.01.2027</p>
  <p>Die Online-Abgabe ist derzeit geschlossen.</p>
</body>
</html>
"""

READING_HTML = """<!DOCTYPE html>
<html lang="de">
<body>
<form id="smartwizard" method="post">
  <div id="step-1">
    <div class="col-lg">
      <h4 class="mb-3 text-primary text-center">Stammdaten</h4>
      <div class="mb-3 row text-center">
        <div class="col">
          <div><p>Max Mustermann</p></div>
          <div><p>Musterstr. 1</p></div>
        </div>
      </div>
    </div>
    <div class="col-lg">
      <h4 class="mb-3 text-primary text-center">Abnahmeort</h4>
      <div class="mb-3 mx-auto text-center">
        <div><p>Musterstr. 1</p></div>
        <div><p>80000 Musterstadt</p></div>
      </div>
    </div>
    <div class="col-lg">
      <h4 class="mb-3 text-primary text-center">Wasserzähler</h4>
      <div class="mb-3 mx-auto text-left">
        <div>
          <label class="form-label">Wasserzählernummer:</label>
          <p class="d-inline-block ml-2 mb-0">12345678</p>
        </div>
      </div>
    </div>
    <input id="reading-date" max="2026-12-19" min="2026-10-10" type="date" name="Input.ReadingDate" value="2026-12-09">
    <input name="__Invariant" type="hidden" value="Input.ReadingDate" />
    <input id="js-actual-reading" maxlength="5" type="text" name="Input.Reading" value="269">
  </div>
  <div id="step-2">
    <div>
      <label class="form-label">Verbrauch (Vorjahr):</label>
      <p id="js-sum-reading">91 m&sup3;</p>
    </div>
  </div>
  <input name="__RequestVerificationToken" type="hidden" value="READING_CSRF_TOKEN_456" />
</form>
<script>
  const consumption = parseInt(reading) - 147
</script>
</body>
</html>
"""

CONFIRMATION_HTML = """<!DOCTYPE html>
<html lang="de">
<body>
  <div id="step-3">
    <h4>Bestätigung</h4>
    <p>Vielen Dank! Ihr Zählerstand wurde erfolgreich übermittelt.</p>
  </div>
</body>
</html>
"""


class _FakeResponse:
    def __init__(self, status: int, url: str, body: str) -> None:
        self.status = status
        self.url = url
        self._body = body

    async def text(self) -> str:
        return self._body

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None


class _FakeCookieJar:
    def clear(self) -> None:
        return None


class _FakeSession:
    def __init__(self, responses: list[_FakeResponse]) -> None:
        self._responses = list(responses)
        self.requests: list[tuple[str, str, dict[str, Any] | None]] = []
        self.cookie_jar = _FakeCookieJar()

    def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.requests.append(("GET", url, None))
        return self._responses.pop(0)

    def post(self, url: str, data: dict[str, Any] | None = None, **kwargs: Any) -> _FakeResponse:
        self.requests.append(("POST", url, data))
        return self._responses.pop(0)


def test_normalize_portal_url() -> None:
    assert api.normalize_portal_url("370") == "https://wzko.komuna.net/Citizen/370"
    assert (
        api.normalize_portal_url("https://wzko.komuna.net/Citizen/370/")
        == "https://wzko.komuna.net/Citizen/370"
    )
    assert (
        api.normalize_portal_url(
            "https://wzko.komuna.net/Citizen/Reading/370?uid=abc&pw=secret"
        )
        == "https://wzko.komuna.net/Citizen/370"
    )


def test_redact_url() -> None:
    url = "https://wzko.komuna.net/Citizen/Reading/370?uid=u1&pw=SECRET123"
    redacted = api.redact_url(url)
    assert "SECRET123" not in redacted
    assert "pw=%2A%2A%2A" in redacted or "pw=***" in redacted


def test_parse_landing_page() -> None:
    info = api.parse_landing_page(LANDING_HTML, "https://wzko.komuna.net/Citizen/370")
    assert info.municipality == "Gemeinde Musterstadt"
    assert info.period_raw == "30.11.2026 - 10.01.2027"
    assert info.period_start == date(2026, 11, 30)
    assert info.period_end == date(2027, 1, 10)
    assert info.login_available is True
    assert info.csrf_token == "LOGIN_CSRF_TOKEN_123"
    assert info.validation_errors == []


def test_parse_reading_page() -> None:
    landing = api.parse_landing_page(LANDING_HTML, "https://wzko.komuna.net/Citizen/370")
    data = api.parse_reading_page(
        READING_HTML,
        landing,
        "https://wzko.komuna.net/Citizen/Reading/370?uid=u1&pw=p1",
    )
    assert data.municipality == "Gemeinde Musterstadt"
    assert data.meter_number == "12345678"
    assert data.current_reading == 269
    assert data.current_reading_date == date(2026, 12, 9)
    assert data.min_reading_date == date(2026, 10, 10)
    assert data.max_reading_date == date(2026, 12, 19)
    assert data.max_digits == 5
    assert data.previous_reading == 147
    assert data.previous_consumption == 91
    assert data.csrf_token == "READING_CSRF_TOKEN_456"
    assert data.invariant_field == "Input.ReadingDate"


@pytest.mark.asyncio
async def test_client_invalid_auth() -> None:
    session = _FakeSession(
        [
            _FakeResponse(200, "https://wzko.komuna.net/Citizen/370", LANDING_HTML),
            _FakeResponse(
                200, "https://wzko.komuna.net/Citizen/370", LANDING_INVALID_AUTH_HTML
            ),
        ]
    )
    client = api.WzkomunaClient(
        "https://wzko.komuna.net/Citizen/370", "wrong", "pw", session=session
    )
    with pytest.raises(api.WzkomunaAuthError, match="Zugangsdaten unbekannt"):
        await client.async_fetch_data()


@pytest.mark.asyncio
async def test_client_portal_closed() -> None:
    session = _FakeSession(
        [
            _FakeResponse(
                200, "https://wzko.komuna.net/Citizen/370", LANDING_CLOSED_HTML
            )
        ]
    )
    client = api.WzkomunaClient("370", "u1", "p1", session=session)
    with pytest.raises(api.WzkomunaPortalClosedError):
        await client.async_fetch_data(allow_closed=False)

    session2 = _FakeSession(
        [
            _FakeResponse(
                200, "https://wzko.komuna.net/Citizen/370", LANDING_CLOSED_HTML
            )
        ]
    )
    client2 = api.WzkomunaClient("370", "u1", "p1", session=session2)
    closed_data = await client2.async_fetch_data(allow_closed=True)
    assert closed_data.submission_window_open is False
    assert closed_data.municipality == "Gemeinde Musterstadt"


@pytest.mark.asyncio
async def test_client_dry_run_does_not_submit() -> None:
    reading_url = "https://wzko.komuna.net/Citizen/Reading/370?uid=u1&pw=p1"
    session = _FakeSession(
        [
            _FakeResponse(200, "https://wzko.komuna.net/Citizen/370", LANDING_HTML),
            _FakeResponse(200, reading_url, READING_HTML),
        ]
    )
    client = api.WzkomunaClient("370", "u1", "p1", session=session)
    result = await client.async_submit_reading(
        reading=275, reading_date=date(2026, 12, 9), dry_run=True
    )
    assert result.success is True
    assert result.dry_run is True
    assert result.submitted_reading == 275
    assert result.calculated_consumption == 275 - 147
    # Only GET login + POST login; NO submission POST
    assert len(session.requests) == 2


@pytest.mark.asyncio
async def test_client_submit_reading_payload_and_verification() -> None:
    reading_url = "https://wzko.komuna.net/Citizen/Reading/370?uid=u1&pw=p1"
    updated_reading_html = READING_HTML.replace('value="269"', 'value="275"')
    session = _FakeSession(
        [
            # Initial login
            _FakeResponse(200, "https://wzko.komuna.net/Citizen/370", LANDING_HTML),
            _FakeResponse(200, reading_url, READING_HTML),
            # Submission POST
            _FakeResponse(200, reading_url, CONFIRMATION_HTML),
            # Verification re-fetch
            _FakeResponse(200, "https://wzko.komuna.net/Citizen/370", LANDING_HTML),
            _FakeResponse(200, reading_url, updated_reading_html),
        ]
    )
    client = api.WzkomunaClient("370", "u1", "p1", session=session)
    result = await client.async_submit_reading(
        reading=275, reading_date=date(2026, 12, 9), dry_run=False
    )
    assert result.success is True
    assert result.dry_run is False
    assert result.submitted_reading == 275
    assert result.portal_confirmed_reading == 275
    assert "erfolgreich" in result.message

    # Verify exact form POST payload sent to komuna
    method, url, payload = session.requests[2]
    assert method == "POST"
    assert url == reading_url
    assert payload == {
        "Input.ReadingDate": "2026-12-09",
        "__Invariant": "Input.ReadingDate",
        "Input.Reading": "275",
        "__RequestVerificationToken": "READING_CSRF_TOKEN_456",
    }


@pytest.mark.asyncio
async def test_client_validates_date_and_digits() -> None:
    reading_url = "https://wzko.komuna.net/Citizen/Reading/370?uid=u1&pw=p1"
    session = _FakeSession(
        [
            _FakeResponse(200, "https://wzko.komuna.net/Citizen/370", LANDING_HTML),
            _FakeResponse(200, reading_url, READING_HTML),
        ]
    )
    client = api.WzkomunaClient("370", "u1", "p1", session=session)
    with pytest.raises(api.WzkomunaValidationError, match="after maximum"):
        await client.async_submit_reading(
            reading=275, reading_date=date(2026, 12, 31), dry_run=True
        )

    session2 = _FakeSession(
        [
            _FakeResponse(200, "https://wzko.komuna.net/Citizen/370", LANDING_HTML),
            _FakeResponse(200, reading_url, READING_HTML),
        ]
    )
    client2 = api.WzkomunaClient("370", "u1", "p1", session=session2)
    with pytest.raises(api.WzkomunaValidationError, match="exceeds portal limit"):
        await client2.async_submit_reading(
            reading=100000, reading_date=date(2026, 12, 9), dry_run=True
        )
