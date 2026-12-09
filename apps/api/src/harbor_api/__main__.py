"""`python -m harbor_api` starts the server."""

import uvicorn

from harbor_common.log import configure_logging
from harbor_common.settings import Settings


def main() -> None:
    settings = Settings()
    configure_logging("api", settings.log_level)
    # log_config=None: keep our JSON logging instead of uvicorn's own format.
    uvicorn.run(
        "harbor_api.app:create_app", factory=True, host="0.0.0.0", port=8000, log_config=None
    )


main()
