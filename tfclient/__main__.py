import asyncio
import logging

from .config import Config
from .errors import AuthError, ClientError, describe
from .pipeline import run
from .tools import TestFlight


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = Config.from_env()
    try:
        print(asyncio.run(run(config, TestFlight(config))))
    except KeyboardInterrupt:
        raise SystemExit("\nCancelled")
    except AuthError as ex:
        raise SystemExit(f"Not logged in, run python -m tfclient.login: {describe(ex)}")
    except ClientError as ex:
        raise SystemExit(f"Failed: {describe(ex)}")


if __name__ == "__main__":
    main()
