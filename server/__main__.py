"""Command line: python -m server <command>

    serve --certificate cert.pem --key key.pem    run the server (HTTPS, port 8443)
    add-device "Reception laptop"                 give a laptop a key; shown once
    add-device "Board laptop" --library Board     ... in a library of its own (default: Everyone)
    list-devices
    remove-device "Reception laptop"              its key stops working at once
    list-libraries                                what each shared library holds, and its laptops

Settings come from environment variables; see server/README.md.
"""

import argparse
import importlib.util
import logging
import sys

from app.job_context import VOICEPRINT_MODEL_FILE
from app.store.paths import REPO_ROOT

from .config import Config
from .devices import DEFAULT_LIBRARY, Devices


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
    if config.engine == "cohere" and not (config.models_dir / setup_models.COHERE_DIR / "model.safetensors").is_file():
        print("AFTERWORD_SERVER_ENGINE is cohere, but its model is missing. Run scripts/setup_models.py --cohere.", file=sys.stderr)
        good = False
    for folder in setup_models.MODEL_FOLDERS:
        good = setup_models.verify(folder, delete=False) and good
    return good


def listen_on(host: str | None, behind_proxy: bool) -> str:
    """The address to listen on. Plain HTTP behind a proxy listens only on this machine unless --host says
    otherwise: inside a container the proxy is elsewhere, and must be let in with --host 0.0.0.0."""
    if host:
        return host
    return "127.0.0.1" if behind_proxy else "0.0.0.0"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m server", description="Afterword's processing server.")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the server")
    serve.add_argument(
        "--host",
        help="the address to listen on: 0.0.0.0 (every address) by default, or 127.0.0.1 with --behind-proxy. "
        "Give --host 0.0.0.0 with --behind-proxy when the proxy runs outside this container",
    )
    serve.add_argument("--port", type=int, default=8443)
    serve.add_argument("--certificate", help="the server's HTTPS certificate (PEM), with its chain")
    serve.add_argument("--key", help="the certificate's private key (PEM)")
    serve.add_argument(
        "--behind-proxy",
        action="store_true",
        help="serve plain HTTP, for a reverse proxy that does HTTPS; never expose this port to the laptops",
    )
    serve.add_argument("--skip-model-check", action="store_true", help="for testing only: start without checking the models")
    add = commands.add_parser("add-device", help="give a laptop a key")
    add.add_argument("name")
    add.add_argument(
        "--library",
        default=DEFAULT_LIBRARY,
        help=f"the shared library the laptop belongs to (default: {DEFAULT_LIBRARY}). Laptops in one library share "
        "its meetings, people and voiceprints, and see nothing of another's",
    )
    commands.add_parser("list-devices", help="list the laptops that have keys")
    commands.add_parser("list-libraries", help="what each shared library holds, and the laptops in it")
    remove = commands.add_parser("remove-device", help="take a laptop's key away")
    remove.add_argument("name", help="its name or id")
    args = parser.parse_args(argv)

    config = Config.from_environment()
    devices = Devices(config.devices_file)

    if args.command == "add-device":
        try:
            device, token = devices.add(args.name, args.library)
        except ValueError as error:
            print(error, file=sys.stderr)
            return 1
        print(f"Added {device.name} ({device.id}) to the library {device.library}.")
        print("Its key, shown only now. Paste it into Afterword's Settings on that laptop, under Processing server:")
        print()
        print(f"    {token}")
        return 0
    if args.command == "list-devices":
        for device in devices.all():
            print(f"{device.id}  {device.created}  {device.library}  {device.name}")
        return 0
    if args.command == "list-libraries":
        from .library import sizes

        held = sizes(config)
        laptops: dict[str, list[str]] = {}
        for device in devices.all():
            laptops.setdefault(device.library, []).append(device.name)
        if not config.library:
            print("This server keeps no shared library (AFTERWORD_SERVER_LIBRARY is off).")
        for name in sorted(set(held) | set(laptops), key=str.lower):
            has = held.get(name, {})
            print(
                f"{name}: {has.get('meetings', 0)} meetings ({has.get('bytes', 0) / 1024**2:,.0f} MB, of which sound "
                f"{has.get('sound_bytes', 0) / 1024**2:,.0f} MB), {has.get('people', 0)} people, "
                f"{has.get('voiceprints', 0)} voiceprints. Laptops: {', '.join(sorted(laptops.get(name, []), key=str.lower)) or 'none'}."
            )
        if config.library:
            import shutil

            where = config.library_dir if config.library_dir.is_dir() else config.data_dir
            if where.is_dir():
                print(f"Free on the disk: {shutil.disk_usage(where).free / 1024**3:,.1f} GB.")
            days = config.keep_sound_days
            print(f"Sound is kept for {days:g} days after each meeting." if days else "Sound is kept until its meeting is deleted.")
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

    uvicorn.run(
        create_app(config),
        host=listen_on(args.host, args.behind_proxy),
        port=args.port,
        ssl_certfile=args.certificate if tls else None,
        ssl_keyfile=args.key if tls else None,
        log_level="info",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
