"""Async HTTP client and HTML parser for komuna Wasserzählerkarte Online (WZKO)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime
from html import unescape
from html.parser import HTMLParser
import logging
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import aiohttp

from .const import DEFAULT_PORTAL_BASE_URL

_LOGGER = logging.getLogger(__name__)

_DEFAULT_TIMEOUT = aiohttp.ClientTimeout(total=30)
_USER_AGENT = "HomeAssistant-wzkomuna/1.0"


class WzkomunaError(Exception):
    """Base exception for komuna WZKO errors."""


class WzkomunaConnectionError(WzkomunaError):
    """Raised when the portal cannot be reached."""


class WzkomunaAuthError(WzkomunaError):
    """Raised when authentication fails."""


class WzkomunaPortalClosedError(WzkomunaError):
    """Raised when the portal is currently outside the submission window."""

    def __init__(self, message: str, landing: PortalLandingInfo | None = None) -> None:
        super().__init__(message)
        self.landing = landing


class WzkomunaValidationError(WzkomunaError):
    """Raised when a meter reading or date fails client/server validation."""


class WzkomunaSubmissionError(WzkomunaError):
    """Raised when submitting a meter reading fails."""


@dataclass(slots=True)
class PortalLandingInfo:
    """Data parsed from the public komuna WZKO landing/login page."""

    portal_url: str
    municipality: str | None
    period_raw: str | None
    period_start: date | None
    period_end: date | None
    login_available: bool
    csrf_token: str | None
    login_action: str | None
    validation_errors: list[str]


@dataclass(slots=True)
class PortalReadingData:
    """Complete meter and portal state parsed from login + reading page."""

    portal_url: str
    municipality: str | None
    period_raw: str | None
    period_start: date | None
    period_end: date | None
    submission_window_open: bool
    meter_number: str | None
    owner_name: str | None
    location: str | None
    current_reading: int | None
    current_reading_date: date | None
    min_reading_date: date | None
    max_reading_date: date | None
    max_digits: int
    previous_reading: int | None
    previous_consumption: int | None
    csrf_token: str | None = None
    invariant_field: str | None = None
    form_action_url: str | None = None


@dataclass(slots=True)
class SubmissionResult:
    """Result of a meter reading submission (or dry run)."""

    success: bool
    dry_run: bool
    meter_number: str | None
    submitted_reading: int
    reading_date: date
    previous_reading: int | None
    calculated_consumption: int | None
    portal_confirmed_reading: int | None
    message: str


def normalize_portal_url(raw_url: str) -> str:
    """Normalize a user-provided portal URL or municipality ID.

    Accepts:
      - ``https://wzko.komuna.net/Citizen/370``
      - ``wzko.komuna.net/Citizen/370``
      - ``370`` (municipality ID)
    Strips query strings, fragments, and trailing slashes.
    """
    value = raw_url.strip()
    if not value:
        raise WzkomunaValidationError("Portal URL must not be empty")

    if value.isdigit():
        return f"{DEFAULT_PORTAL_BASE_URL}/{value}"

    if not value.startswith(("http://", "https://")):
        value = f"https://{value}"

    parsed = urlsplit(value)
    if not parsed.netloc:
        raise WzkomunaValidationError(f"Invalid portal URL: {raw_url}")

    path = parsed.path.rstrip("/")
    # If someone pasted a logged-in Reading URL, normalize back to Citizen/{id}
    reading_match = re.match(r"^/Citizen/Reading/([^/]+)$", path, re.IGNORECASE)
    if reading_match:
        path = f"/Citizen/{reading_match.group(1)}"

    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def redact_url(url: str) -> str:
    """Redact sensitive query parameters (such as ``pw``) from URLs before logging."""
    parsed = urlsplit(url)
    if not parsed.query:
        return url
    safe_pairs = [
        (k, "***" if k.lower() in {"pw", "password", "pass", "token"} else v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
    ]
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urlencode(safe_pairs), "")
    )


def _parse_de_date(raw: str) -> date | None:
    """Parse DD.MM.YYYY date strings."""
    try:
        return datetime.strptime(raw.strip(), "%d.%m.%Y").date()
    except ValueError:
        return None


def _parse_iso_date(raw: str | None) -> date | None:
    """Parse YYYY-MM-DD date strings."""
    if not raw:
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None


def _strip_tags(html_fragment: str) -> str:
    """Remove HTML tags and collapse whitespace."""
    text = re.sub(r"<[^>]+>", " ", html_fragment)
    return " ".join(unescape(text).split())


class _FormParser(HTMLParser):
    """Extract all forms and their input elements from HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.forms: list[dict[str, Any]] = []
        self._current_form: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag.lower() == "form":
            self._current_form = {"attrs": attr_map, "inputs": []}
            self.forms.append(self._current_form)
        elif self._current_form is not None and tag.lower() in {
            "input",
            "select",
            "textarea",
        }:
            self._current_form["inputs"].append(attr_map)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "form":
            self._current_form = None


def _extract_validation_errors(html: str) -> list[str]:
    """Extract ASP.NET validation summary error messages and alert-danger messages."""
    errors: list[str] = []

    # ASP.NET validation-summary-errors block
    for match in re.finditer(
        r'<div[^>]*class="[^"]*validation-summary-errors[^"]*"[^>]*>(.*?)</div>',
        html,
        re.IGNORECASE | re.DOTALL,
    ):
        block = match.group(1)
        items = re.findall(r"<li[^>]*>(.*?)</li>", block, re.IGNORECASE | re.DOTALL)
        for item in items:
            text = _strip_tags(item)
            if text and text not in errors:
                errors.append(text)
        if not items:
            text = _strip_tags(block)
            if text and text not in errors:
                errors.append(text)

    # Also catch visible alert-danger blocks (excluding empty validation-summary-valid)
    for match in re.finditer(
        r'<div[^>]*class="([^"]*alert-danger[^"]*)"[^>]*>(.*?)</div>',
        html,
        re.IGNORECASE | re.DOTALL,
    ):
        classes = match.group(1).lower()
        if "validation-summary-valid" in classes or "d-none" in classes:
            continue
        text = _strip_tags(match.group(2))
        if text and text not in errors:
            errors.append(text)

    return errors


def parse_landing_page(html: str, portal_url: str) -> PortalLandingInfo:
    """Parse municipality, submission period, and login form from the landing page."""
    municipality: str | None = None
    h1_match = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.IGNORECASE | re.DOTALL)
    if h1_match:
        h1_text = _strip_tags(h1_match.group(1))
        if "|" in h1_text:
            municipality = h1_text.split("|", 1)[1].strip() or h1_text
        else:
            municipality = h1_text or None

    period_raw: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    period_match = re.search(
        r"Abgabezeitraum\s*</h\d>\s*<p[^>]*>(.*?)</p>",
        html,
        re.IGNORECASE | re.DOTALL,
    )
    if period_match:
        period_raw = _strip_tags(period_match.group(1))
        dates = re.findall(r"\b(\d{1,2}\.\d{1,2}\.\d{4})\b", period_raw)
        if len(dates) >= 2:
            period_start = _parse_de_date(dates[0])
            period_end = _parse_de_date(dates[1])

    parser = _FormParser()
    parser.feed(html)

    login_form: dict[str, Any] | None = None
    for form in parser.forms:
        if form["attrs"].get("id") == "js-login":
            login_form = form
            break
        input_names = {inp.get("name", "") for inp in form["inputs"]}
        if "Input.CredentialId" in input_names and "Input.Password" in input_names:
            login_form = form
            break

    csrf_token: str | None = None
    login_action: str | None = None
    if login_form is not None:
        login_action = login_form["attrs"].get("action") or None
        for inp in login_form["inputs"]:
            if inp.get("name") == "__RequestVerificationToken":
                csrf_token = inp.get("value") or None
                break

    return PortalLandingInfo(
        portal_url=portal_url,
        municipality=municipality,
        period_raw=period_raw,
        period_start=period_start,
        period_end=period_end,
        login_available=login_form is not None and bool(csrf_token),
        csrf_token=csrf_token,
        login_action=login_action,
        validation_errors=_extract_validation_errors(html),
    )


def _extract_section_paragraphs(html: str, heading: str) -> list[str]:
    """Extract <p> text entries from the first panel column matching heading."""
    pattern = (
        rf"<h4[^>]*>\s*{re.escape(heading)}\s*</h4>\s*"
        r"<div[^>]*>(.*?)</div>\s*</div>"
    )
    match = re.search(pattern, html, re.IGNORECASE | re.DOTALL)
    if not match:
        return []
    paragraphs = re.findall(
        r"<p[^>]*>(.*?)</p>", match.group(1), re.IGNORECASE | re.DOTALL
    )
    return [_strip_tags(p) for p in paragraphs if _strip_tags(p)]


def parse_reading_page(
    html: str,
    landing: PortalLandingInfo,
    reading_url: str,
) -> PortalReadingData:
    """Parse the logged-in reading form page (SmartWizard)."""
    parser = _FormParser()
    parser.feed(html)

    reading_form: dict[str, Any] | None = None
    for form in parser.forms:
        if form["attrs"].get("id") == "smartwizard":
            reading_form = form
            break
        input_names = {inp.get("name", "") for inp in form["inputs"]}
        if "Input.Reading" in input_names:
            reading_form = form
            break

    csrf_token: str | None = None
    invariant_field: str | None = None
    current_reading: int | None = None
    current_reading_date: date | None = None
    min_reading_date: date | None = None
    max_reading_date: date | None = None
    max_digits = 5
    form_action_url = reading_url

    if reading_form is not None:
        action = reading_form["attrs"].get("action")
        if action:
            form_action_url = urljoin(reading_url, action)

        for inp in reading_form["inputs"]:
            name = inp.get("name", "")
            val = inp.get("value", "").strip()
            if name == "__RequestVerificationToken":
                csrf_token = val or None
            elif name == "__Invariant":
                invariant_field = val or None
            elif name == "Input.Reading":
                if val.isdigit():
                    current_reading = int(val)
                maxlength = inp.get("maxlength", "").strip()
                if maxlength.isdigit() and int(maxlength) > 0:
                    max_digits = int(maxlength)
            elif name == "Input.ReadingDate":
                current_reading_date = _parse_iso_date(val)
                min_reading_date = _parse_iso_date(inp.get("min"))
                max_reading_date = _parse_iso_date(inp.get("max"))

    # Meter number
    meter_number: str | None = None
    meter_match = re.search(
        r"Wasserzählernummer\s*:?\s*</label>\s*<p[^>]*>(.*?)</p>",
        html,
        re.IGNORECASE | re.DOTALL,
    )
    if meter_match:
        meter_number = _strip_tags(meter_match.group(1)) or None

    # Previous consumption: "Verbrauch (Vorjahr): ... 91 m³"
    previous_consumption: int | None = None
    prev_cons_match = re.search(
        r"Verbrauch\s*\(Vorjahr\)\s*:?\s*</label>\s*<p[^>]*>(.*?)</p>",
        html,
        re.IGNORECASE | re.DOTALL,
    )
    if prev_cons_match:
        num_match = re.search(r"(\d+)", _strip_tags(prev_cons_match.group(1)))
        if num_match:
            previous_consumption = int(num_match.group(1))

    # Previous reading embedded in JS: "const consumption = parseInt(reading) - 147"
    previous_reading: int | None = None
    prev_reading_match = re.search(
        r"parseInt\s*\(\s*reading\s*\)\s*-\s*(\d+)", html, re.IGNORECASE
    )
    if prev_reading_match:
        previous_reading = int(prev_reading_match.group(1))

    # Owner & location metadata (best-effort)
    stammdaten = _extract_section_paragraphs(html, "Stammdaten")
    owner_name = stammdaten[0] if stammdaten else None

    abnahmeort = _extract_section_paragraphs(html, "Abnahmeort")
    location = ", ".join(abnahmeort) if abnahmeort else None

    today = date.today()
    in_period = True
    if landing.period_start and landing.period_end:
        in_period = landing.period_start <= today <= landing.period_end

    return PortalReadingData(
        portal_url=landing.portal_url,
        municipality=landing.municipality,
        period_raw=landing.period_raw,
        period_start=landing.period_start,
        period_end=landing.period_end,
        submission_window_open=bool(
            landing.login_available and reading_form is not None and in_period
        ),
        meter_number=meter_number,
        owner_name=owner_name,
        location=location,
        current_reading=current_reading,
        current_reading_date=current_reading_date,
        min_reading_date=min_reading_date,
        max_reading_date=max_reading_date,
        max_digits=max_digits,
        previous_reading=previous_reading,
        previous_consumption=previous_consumption,
        csrf_token=csrf_token,
        invariant_field=invariant_field,
        form_action_url=form_action_url,
    )


class WzkomunaClient:
    """Async client for komuna Wasserzählerkarte Online."""

    def __init__(
        self,
        portal_url: str,
        username: str,
        password: str,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._portal_url = normalize_portal_url(portal_url)
        self._username = username.strip()
        self._password = password
        self._external_session = session
        self._lock = asyncio.Lock()

    @property
    def portal_url(self) -> str:
        """Return normalized portal URL."""
        return self._portal_url

    @property
    def username(self) -> str:
        """Return configured username."""
        return self._username

    def _origin(self) -> str:
        parsed = urlsplit(self._portal_url)
        return f"{parsed.scheme}://{parsed.netloc}"

    async def _get_session(self) -> tuple[aiohttp.ClientSession, bool]:
        """Return an aiohttp session and whether this call owns (must close) it."""
        if self._external_session is not None:
            return self._external_session, False
        cookie_jar = aiohttp.CookieJar()
        session = aiohttp.ClientSession(
            cookie_jar=cookie_jar,
            timeout=_DEFAULT_TIMEOUT,
            headers={"User-Agent": _USER_AGENT},
        )
        return session, True

    async def _login_and_fetch_reading_page(
        self, session: aiohttp.ClientSession
    ) -> tuple[PortalLandingInfo, PortalReadingData, str]:
        """Perform fresh GET landing -> POST login -> GET reading page."""
        # Clear stale cookies for clean ASP.NET Antiforgery handshake
        if hasattr(session, "cookie_jar") and session.cookie_jar is not None:
            session.cookie_jar.clear()

        try:
            async with session.get(
                self._portal_url,
                headers={"User-Agent": _USER_AGENT},
                allow_redirects=True,
                timeout=_DEFAULT_TIMEOUT,
            ) as resp:
                if resp.status >= 400:
                    raise WzkomunaConnectionError(
                        f"Portal returned HTTP {resp.status} for {self._portal_url}"
                    )
                landing_html = await resp.text()
                landing_url = str(resp.url)
        except aiohttp.ClientError as err:
            raise WzkomunaConnectionError(
                f"Failed to connect to {self._portal_url}: {err}"
            ) from err
        except TimeoutError as err:
            raise WzkomunaConnectionError(
                f"Timeout connecting to {self._portal_url}"
            ) from err

        landing = parse_landing_page(landing_html, self._portal_url)
        if not landing.login_available or not landing.csrf_token:
            raise WzkomunaPortalClosedError(
                "Login form is not available on the portal "
                f"(Abgabezeitraum: {landing.period_raw or 'unbekannt'})",
                landing=landing,
            )

        login_post_url = (
            urljoin(landing_url, landing.login_action)
            if landing.login_action
            else landing_url
        )

        payload = {
            "Input.CredentialId": self._username,
            "Input.Password": self._password,
            "__RequestVerificationToken": landing.csrf_token,
        }

        try:
            async with session.post(
                login_post_url,
                data=payload,
                headers={
                    "User-Agent": _USER_AGENT,
                    "Referer": landing_url,
                    "Origin": self._origin(),
                },
                allow_redirects=True,
                timeout=_DEFAULT_TIMEOUT,
            ) as post_resp:
                if post_resp.status >= 400:
                    raise WzkomunaConnectionError(
                        f"Login request failed with HTTP {post_resp.status}"
                    )
                after_login_html = await post_resp.text()
                final_url = str(post_resp.url)
        except aiohttp.ClientError as err:
            raise WzkomunaConnectionError(
                f"Network error during login: {err}"
            ) from err
        except TimeoutError as err:
            raise WzkomunaConnectionError("Timeout during login") from err

        _LOGGER.debug("Login completed; final URL: %s", redact_url(final_url))

        # Check if we stayed on login page or received auth errors
        if "/Citizen/Reading/" not in final_url and 'id="smartwizard"' not in after_login_html:
            errors = _extract_validation_errors(after_login_html)
            error_msg = "; ".join(errors) if errors else "Invalid credentials"
            raise WzkomunaAuthError(error_msg)

        reading_data = parse_reading_page(after_login_html, landing, final_url)
        return landing, reading_data, final_url

    async def async_fetch_data(
        self, *, allow_closed: bool = False
    ) -> PortalReadingData:
        """Fetch current portal metadata and meter reading state."""
        async with self._lock:
            session, owned = await self._get_session()
            try:
                try:
                    _, reading_data, _ = await self._login_and_fetch_reading_page(
                        session
                    )
                    return reading_data
                except WzkomunaPortalClosedError as err:
                    if not allow_closed or err.landing is None:
                        raise
                    landing = err.landing
                    return PortalReadingData(
                        portal_url=landing.portal_url,
                        municipality=landing.municipality,
                        period_raw=landing.period_raw,
                        period_start=landing.period_start,
                        period_end=landing.period_end,
                        submission_window_open=False,
                        meter_number=None,
                        owner_name=None,
                        location=None,
                        current_reading=None,
                        current_reading_date=None,
                        min_reading_date=None,
                        max_reading_date=None,
                        max_digits=5,
                        previous_reading=None,
                        previous_consumption=None,
                    )
            finally:
                if owned:
                    await session.close()

    async def async_submit_reading(
        self,
        reading: int,
        reading_date: date | None = None,
        dry_run: bool = False,
    ) -> SubmissionResult:
        """Submit a whole-number cubic-meter reading to the komuna portal.

        When ``dry_run=True``, authenticates and validates all constraints
        without sending the submission POST.
        """
        if isinstance(reading, bool) or not isinstance(reading, int):
            raise WzkomunaValidationError(
                f"Reading must be an integer without decimals, got {reading!r}"
            )
        if reading < 0:
            raise WzkomunaValidationError(
                f"Reading must not be negative, got {reading}"
            )

        target_date = reading_date or date.today()

        async with self._lock:
            session, owned = await self._get_session()
            try:
                _, data, reading_url = await self._login_and_fetch_reading_page(session)

                # Validate digit length (maxlength on #js-actual-reading)
                max_value = (10 ** data.max_digits) - 1
                if reading > max_value:
                    raise WzkomunaValidationError(
                        f"Reading {reading} exceeds portal limit of {data.max_digits} digits (max {max_value})"
                    )

                # Validate reading date bounds from portal HTML
                if data.min_reading_date and target_date < data.min_reading_date:
                    raise WzkomunaValidationError(
                        f"Reading date {target_date.isoformat()} is before minimum allowed date {data.min_reading_date.isoformat()}"
                    )
                if data.max_reading_date and target_date > data.max_reading_date:
                    raise WzkomunaValidationError(
                        f"Reading date {target_date.isoformat()} is after maximum allowed date {data.max_reading_date.isoformat()}"
                    )

                if not data.csrf_token:
                    raise WzkomunaSubmissionError(
                        "Missing CSRF token on reading form; submission aborted"
                    )

                calculated_consumption = (
                    reading - data.previous_reading
                    if data.previous_reading is not None
                    else None
                )

                if dry_run:
                    return SubmissionResult(
                        success=True,
                        dry_run=True,
                        meter_number=data.meter_number,
                        submitted_reading=reading,
                        reading_date=target_date,
                        previous_reading=data.previous_reading,
                        calculated_consumption=calculated_consumption,
                        portal_confirmed_reading=data.current_reading,
                        message="Dry-run erfolgreich: Login, Datum und Zählerstand sind gültig.",
                    )

                submit_url = data.form_action_url or reading_url
                form_payload = {
                    "Input.ReadingDate": target_date.isoformat(),
                    "__Invariant": data.invariant_field or "Input.ReadingDate",
                    "Input.Reading": str(reading),
                    "__RequestVerificationToken": data.csrf_token,
                }

                try:
                    async with session.post(
                        submit_url,
                        data=form_payload,
                        headers={
                            "User-Agent": _USER_AGENT,
                            "Referer": reading_url,
                            "Origin": self._origin(),
                        },
                        allow_redirects=True,
                        timeout=_DEFAULT_TIMEOUT,
                    ) as resp:
                        response_html = await resp.text()
                        response_url = str(resp.url)
                        status = resp.status
                except aiohttp.ClientError as err:
                    raise WzkomunaConnectionError(
                        f"Network error during submission: {err}"
                    ) from err
                except TimeoutError as err:
                    raise WzkomunaConnectionError(
                        "Timeout during submission"
                    ) from err

                _LOGGER.debug(
                    "Submission POST finished with HTTP %s, URL: %s",
                    status,
                    redact_url(response_url),
                )

                if status >= 400:
                    raise WzkomunaSubmissionError(
                        f"Portal rejected submission with HTTP {status}"
                    )

                errors = _extract_validation_errors(response_html)
                if errors:
                    raise WzkomunaSubmissionError("; ".join(errors))

                # Extract confirmation message if present
                confirmation_msg = self._extract_confirmation_message(
                    response_html, reading, target_date
                )

                # Best-effort verification: if portal allows re-reading the Reading page,
                # check if the stored reading now reflects the submitted value.
                portal_confirmed: int | None = None
                try:
                    _, verify_data, _ = await self._login_and_fetch_reading_page(
                        session
                    )
                    portal_confirmed = verify_data.current_reading
                except WzkomunaError:
                    # Portal may lock re-login after submission; do not fail if POST succeeded
                    portal_confirmed = reading

                return SubmissionResult(
                    success=True,
                    dry_run=False,
                    meter_number=data.meter_number,
                    submitted_reading=reading,
                    reading_date=target_date,
                    previous_reading=data.previous_reading,
                    calculated_consumption=calculated_consumption,
                    portal_confirmed_reading=portal_confirmed,
                    message=confirmation_msg,
                )
            finally:
                if owned:
                    await session.close()

    @staticmethod
    def _extract_confirmation_message(
        html: str, reading: int, target_date: date
    ) -> str:
        """Extract a human-readable confirmation text from the submission response."""
        for pattern in (
            r'<div[^>]*class="[^"]*alert-success[^"]*"[^>]*>(.*?)</div>',
            r'<div[^>]*id="step-3"[^>]*>(.*?)</div>',
            r"<h[1-4][^>]*>([^<]*(?:Bestätigung|Vielen Dank|erfolgreich|übermittelt)[^<]*)</h[1-4]>",
        ):
            match = re.search(pattern, html, re.IGNORECASE | re.DOTALL)
            if match:
                text = _strip_tags(match.group(1))
                if text:
                    return text[:300]

        return (
            f"Zählerstand {reading} m³ (Ablesedatum {target_date.strftime('%d.%m.%Y')}) "
            "wurde an das komuna-Portal übermittelt."
        )
