import asyncio

from intake_api.infrastructure.config import get_settings
from intake_api.infrastructure.logging import configure_logging
from intake_integration_worker.microsoft import MicrosoftCertificateSender
from intake_integration_worker.worker import (
    HttpxZapierSender,
    IntegrationWorker,
    OutboxRepository,
    run_forever,
)
from intake_orchestrator.repository import build_async_engine, build_async_session_factory


async def async_main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = build_async_engine(settings)
    sender = HttpxZapierSender(settings)
    # Approved certificates also go to SharePoint and Dynamics 365 when those are configured.
    microsoft = (
        MicrosoftCertificateSender(settings, sender) if settings.microsoft_configured else None
    )
    try:
        worker = IntegrationWorker(
            repository=OutboxRepository(build_async_session_factory(engine)),
            sender=microsoft or sender,
            settings=settings,
        )
        await run_forever(worker, settings.webhook_poll_seconds)
    finally:
        if microsoft is not None:
            await microsoft.close()
        await sender.close()
        await engine.dispose()


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
