"""One-time login — opens a visible browser, you log in, it saves the session.

Usage: uv run python -m inputs.collectors.fb_login

After logging in, close the browser. The session is saved to data/fb_session/
and the collector will reuse it automatically.
"""
import argparse
import asyncio
from pathlib import Path

from camoufox.async_api import AsyncCamoufox

from inputs.collectors.facebook_marketplace import PROXY_CONFIG, SESSION_DIR


async def login(session_dir: Path = SESSION_DIR):
    session_dir.mkdir(parents=True, exist_ok=True)

    async with AsyncCamoufox(
        headless=False,
        persistent_context=True,
        user_data_dir=str(session_dir),
        os="windows",
        proxy=PROXY_CONFIG,
        i_know_what_im_doing=True,
    ) as context:
        page = await context.new_page()
        await page.goto("https://www.facebook.com/login")
        print("Log in to Facebook in the browser window.")
        print("When you're done and see your feed, close the browser.")
        # Wait until the browser is closed by the user
        await page.wait_for_event("close", timeout=0)

    print(f"Session saved to {session_dir}")


def main():
    parser = argparse.ArgumentParser(description="Log in to Facebook and save the browser session.")
    parser.add_argument("--session-dir", type=Path, default=SESSION_DIR, help="Browser profile directory")
    args = parser.parse_args()
    asyncio.run(login(args.session_dir))


if __name__ == "__main__":
    main()
