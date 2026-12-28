"""Client for the SUEZ eMIS customer portal (hourly water consumption).

The portal is an ASP.NET WebForms site with no API. After a form login the
page Site_Energie.aspx?Affichage=CourbeMois&Annee=YYYY&Mois=MM carries one
month of hourly consumption (litres) in an HTML table, which is parsed here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import html
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import aiohttp

LOGIN_PAGE = "Login.aspx"
CURVE_PAGE = "Site_Energie.aspx"

USERNAME_SUFFIX = "TextBoxIdentifiant"
PASSWORD_SUFFIX = "TextBoxMotDePasse"
SUBMIT_SUFFIX = "ButtonConnexion"
LANGUAGE_SUFFIX = "DropDownListLangues"

# The portal formats dates by the request language; the parser expects Czech.
LANGUAGE = "cs"
HEADERS = {"Accept-Language": "cs-CZ,cs;q=0.9"}

_INPUT_RE = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
_ATTR_RE = re.compile(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_ROW_RE = re.compile(
    r'<td[^>]*class="TableauEnergieLabel"[^>]*>\s*'
    r"(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2}):(\d{2})\s*</td>\s*"
    r"<td[^>]*>(.*?)</td>",
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")
_SELECT_NAME_RE = re.compile(r'<select\b[^>]*\bname="([^"]+)"', re.IGNORECASE)
_LABEL_CELL = "TableauEnergieLabel"


class EmisError(Exception):
    """The portal could not be read."""


class EmisAuthError(EmisError):
    """The portal refused the credentials."""


@dataclass(frozen=True, slots=True)
class Reading:
    """Consumption in litres for the hour starting at `start` (portal local time)."""

    start: datetime
    litres: float


def parse_inputs(page: str) -> list[dict[str, str]]:
    """Return the attributes of every <input> element in the page."""
    inputs = []
    for tag in _INPUT_RE.findall(page):
        attrs = {
            name.lower(): html.unescape(dq or sq)
            for name, dq, sq in _ATTR_RE.findall(tag)
        }
        if attrs.get("name"):
            inputs.append(attrs)
    return inputs


def build_login_form(page: str, username: str, password: str) -> dict[str, str]:
    """Build the POST body for the login form found in `page`."""
    form: dict[str, str] = {}
    found = set()
    for attrs in parse_inputs(page):
        name = attrs["name"]
        kind = attrs.get("type", "text").lower()
        if name.endswith(USERNAME_SUFFIX):
            form[name] = username
            found.add("user")
        elif name.endswith(PASSWORD_SUFFIX):
            form[name] = password
            found.add("password")
        elif kind == "submit":
            if name.endswith(SUBMIT_SUFFIX):
                form[name] = attrs.get("value", "")
                found.add("submit")
        elif kind in ("hidden", "text"):
            form[name] = attrs.get("value", "")
    for name in _SELECT_NAME_RE.findall(page):
        if name.endswith(LANGUAGE_SUFFIX):
            form[html.unescape(name)] = LANGUAGE
    if found != {"user", "password", "submit"}:
        raise EmisError("Login form not recognised; the portal may have changed")
    return form


def parse_readings(page: str) -> list[Reading]:
    """Extract the hourly readings from a consumption-curve page.

    Raises EmisError when the page has data rows but none could be read, so
    a changed page format is reported instead of looking like "no data".
    """
    readings = []
    for day, month, year, hour, minute, cell in _ROW_RE.findall(page):
        text = html.unescape(_TAG_RE.sub("", cell))
        text = text.replace("\xa0", "").replace(" ", "").replace(",", ".").strip()
        if not text:
            continue
        try:
            litres = float(text)
        except ValueError:
            continue
        readings.append(
            Reading(
                datetime(int(year), int(month), int(day), int(hour), int(minute)),
                litres,
            )
        )
    if not readings and page.count(_LABEL_CELL) > 0 and not _ROW_RE.search(page):
        raise EmisError("Consumption table found but its rows were not understood")
    return readings


class EmisClient:
    """Reads hourly water consumption from an eMIS portal."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        username: str,
        password: str,
    ) -> None:
        """`session` must own its cookie jar; the login lives in its cookies."""
        self._session = session
        self._base = base_url.rstrip("/")
        self._username = username
        self._password = password

    def _url(self, page: str) -> str:
        return f"{self._base}/{page}"

    async def login(self) -> None:
        """Log in; raises EmisAuthError when the credentials are refused."""
        async with self._session.get(
            self._url(LOGIN_PAGE), headers=HEADERS
        ) as resp:
            resp.raise_for_status()
            page = await resp.text()
        form = build_login_form(page, self._username, self._password)
        async with self._session.post(
            self._url(LOGIN_PAGE), data=form, headers=HEADERS
        ) as resp:
            resp.raise_for_status()
            if LOGIN_PAGE.lower() in resp.url.name.lower():
                raise EmisAuthError("Login refused")

    async def fetch_month(self, year: int, month: int) -> list[Reading]:
        """Return the hourly readings the portal has for one month."""
        params = {"Affichage": "CourbeMois", "Annee": str(year), "Mois": f"{month:02d}"}
        for attempt in (1, 2):
            async with self._session.get(
                self._url(CURVE_PAGE), params=params, headers=HEADERS
            ) as resp:
                resp.raise_for_status()
                on_login_page = LOGIN_PAGE.lower() in resp.url.name.lower()
                page = await resp.text()
            if not on_login_page:
                return parse_readings(page)
            if attempt == 1:
                await self.login()
        raise EmisError("Session was not accepted after logging in")
