"""NBA MCP Server - Access NBA statistics via Model Context Protocol."""

import asyncio

from . import startup as startup
from .server import async_main

__version__ = "0.3.0"


def main():
    """Entry point that runs the async main function."""
    asyncio.run(async_main())


__all__ = ["main", "__version__"]
