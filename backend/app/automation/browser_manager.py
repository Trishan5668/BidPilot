import hashlib
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from playwright.async_api import BrowserContext, Page, Playwright, async_playwright

from app.automation.security_guard import is_official_gem_url


def default_profile_directory() -> Path:
    app_data = Path(
        os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")
    )
    return app_data / "BidPilot" / "GeMBrowserProfile"


class BrowserSessionManager:
    def __init__(
        self,
        profile_directory: Path | None = None,
        *,
        headless: bool = False,
        allow_localhost: bool = False,
    ) -> None:
        self.profile_directory = profile_directory or default_profile_directory()
        self.screenshot_directory = self.profile_directory / "screenshots"
        self.headless = headless
        self.allow_localhost = allow_localhost
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._active_page: Page | None = None

    @property
    def running(self) -> bool:
        return self._context is not None and not self._context.is_closed()

    async def start(self) -> BrowserContext:
        if self.running:
            if self._context is None:
                raise RuntimeError("The persistent browser did not start.")
            return self._context
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None
        self.profile_directory.mkdir(parents=True, exist_ok=True)
        self.screenshot_directory.mkdir(parents=True, exist_ok=True)
        self._playwright = await async_playwright().start()
        try:
            self._context = await self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_directory),
                headless=self.headless,
                accept_downloads=False,
            )
        except Exception:
            await self._playwright.stop()
            self._playwright = None
            raise
        pages = self._context.pages
        self._active_page = pages[-1] if pages else await self._context.new_page()
        return self._context

    async def active_page(self) -> Page:
        context = await self.start()
        pages = [page for page in context.pages if not page.is_closed()]
        if self._active_page is None or self._active_page.is_closed():
            self._active_page = pages[-1] if pages else await context.new_page()
        return self._active_page

    async def navigate(self, url: str) -> Page:
        if not is_official_gem_url(url, allow_localhost=self.allow_localhost):
            raise ValueError("Only official HTTPS GeM pages may be opened.")
        page = await self.active_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        if not is_official_gem_url(page.url, allow_localhost=self.allow_localhost):
            raise ValueError("Navigation redirected outside the allowed GeM domain.")
        return page

    async def new_tab(self, url: str | None = None) -> Page:
        context = await self.start()
        page = await context.new_page()
        self._active_page = page
        if url is not None:
            if not is_official_gem_url(url, allow_localhost=self.allow_localhost):
                raise ValueError("Only official HTTPS GeM pages may be opened.")
            await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            if not is_official_gem_url(page.url, allow_localhost=self.allow_localhost):
                raise ValueError("Navigation redirected outside the allowed GeM domain.")
        return page

    async def switch_tab(self, index: int) -> Page:
        context = await self.start()
        pages = [page for page in context.pages if not page.is_closed()]
        if not 0 <= index < len(pages):
            raise ValueError("The requested browser tab does not exist.")
        self._active_page = pages[index]
        return self._active_page

    async def refresh(self) -> Page:
        page = await self.active_page()
        if not is_official_gem_url(page.url, allow_localhost=self.allow_localhost):
            raise ValueError("The active page is not an allowed GeM page.")
        await page.reload(wait_until="domcontentloaded", timeout=30_000)
        return page

    async def capture_screenshot(self, label: str) -> tuple[Path, str]:
        page = await self.active_page()
        safe_label = "".join(
            character for character in label if character.isalnum() or character in "-_"
        )[:48] or "checkpoint"
        path = self.screenshot_directory / (
            f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{safe_label}-{uuid.uuid4().hex[:8]}.png"
        )
        await page.screenshot(path=path, full_page=False)
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    async def state(self) -> dict[str, object]:
        page = await self.active_page()
        context = await self.start()
        parsed_url = urlsplit(page.url)
        return {
            "running": self.running,
            "current_url": urlunsplit(
                (parsed_url.scheme, parsed_url.netloc, parsed_url.path, "", "")
            )[:2_048],
            "page_title": (await page.title())[:500],
            "open_tab_count": len([item for item in context.pages if not item.is_closed()]),
        }

    async def close(self) -> None:
        context, playwright = self._context, self._playwright
        self._context = None
        self._playwright = None
        self._active_page = None
        try:
            if context is not None and not context.is_closed():
                await context.close()
        finally:
            if playwright is not None:
                await playwright.stop()
