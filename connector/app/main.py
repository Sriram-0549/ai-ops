import asyncio
import logging
import signal

from app.config import ConnectorSettings
from app.runner import ConnectorRunner
from security.redaction import SecretScrubbingFilter


def configure_connector_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    scrub = SecretScrubbingFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(scrub)


async def _amain() -> None:
    settings = ConnectorSettings()
    configure_connector_logging(settings.log_level)
    runner = ConnectorRunner(settings)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, runner.request_shutdown)
        except NotImplementedError:
            # Windows event loop may not support add_signal_handler for SIGTERM
            pass

    await runner.run_forever()


def main() -> None:
    try:
        asyncio.run(_amain())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
