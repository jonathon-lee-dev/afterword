"""Command line: python -m server <command>

    serve --certificate cert.pem --key key.pem    run the server (HTTPS, port 8443)
    add-device "Reception laptop"                 give a laptop a key; shown once
    list-devices
    remove-device "Reception laptop"              its key stops working at once

Settings come from environment variables; see server/README.md.
"""

import argparse
import importlib.util
import logging
import sys

from app.job_context import VOICEPRINT_MODEL_FILE
from app.store.paths import REPO_ROOT

from .config import Config
from .devices import Devices


def check_models(config: Config) -> bool:
    """Check the installed models against scripts/model_hashes.json, as the laptop's setup does, without
    deleting anything. The server must use exactly the models the laptops use, or voiceprints made on one
    would not match on the other."""
    spec = importlib.util.spec_from_file_location("setup_models", REPO_ROOT / "scripts" / "setup_models.py")
    setup_models = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup_models)
    if config.models_dir.resolve() != setup_models.MODELS_DIR.resolve():
        print(f"Models are checked in {setup_models.MODELS_DIR} only; mount them there.", file=sys.stderr)
        return False
    good = (config.models_dir / VOICEPRINT_MODEL_FILE).is_file()
    if not good:
        print(f"The voiceprint model is missing: {config.models_dir / VOICEPRINT_MODEL_FILE}", file=sys.stderr)
    for folder in setup_models.MODEL_FOLDERS:
        good = setup_models.verify(folder, delete=False) and good
    return good


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m server", description="Afterword's processing server.")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the server")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8443)
    serve.add_argument("--certificate", help="the server's HTTPS certificate (PEM), with its chain")
    serve.add_argument("--key", help="the certificate's private key (PEM)")
    serve.add_argument(
        "--behind-proxy",
        action="store_true",
        help="serve plain HTTP, for a reverse proxy on the same machine that does HTTPS; never expose this port",
    )
    serve.add_argument("--skip-model-check", action="store_true", help="for testing only: start without checking the models")
    add = commands.add_parser("add-device", help="give a laptop a key")
    add.add_argument("name")
    commands.add_parser("list-devices", help="list the laptops that have keys")
    remove = commands.add_parser("remove-device", help="take a laptop's key away")
    remove.add_argument("name", help="its name or id")
    args = parser.parse_args(argv)

    config = Config.from_environment()
    devices = Devices(config.devices_file)

    if args.command == "add-device":
        try:
            device, token = devices.add(args.name)
        except ValueError as error:
            print(error, file=sys.stderr)
            return 1
        print(f"Added {device.name} ({device.id}).")
        print("Its key, shown only now. Paste it into Afterword's Settings on that laptop, under Processing server:")
        print()
        print(f"    {token}")
        return 0
    if args.command == "list-devices":
        for device in devices.all():
            print(f"{device.id}  {device.created}  {device.name}")
        return 0
    if args.command == "remove-device":
        device = devices.remove(args.name)
        if device is None:
            print(f"No device called {args.name!r}.", file=sys.stderr)
            return 1
        print(f"Removed {device.name} ({device.id}). Its key no longer works.")
        return 0

    # serve
    tls = bool(args.certificate and args.key)
    if not tls and not args.behind_proxy:
        print("Give --certificate and --key: laptops only connect over HTTPS.", file=sys.stderr)
        return 1
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not args.skip_model_check and not check_models(config):
        print("The models do not match the ones Afterword was tested with. Run scripts/setup_models.py.", file=sys.stderr)
        return 1
    import uvicorn

    from .api import create_app

    host = "127.0.0.1" if args.behind_proxy and args.host == "0.0.0.0" else args.host
    uvicorn.run(
        create_app(config),
        host=host,
        port=args.port,
        ssl_certfile=args.certificate if tls else None,
        ssl_keyfile=args.key if tls else None,
        log_level="info",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
