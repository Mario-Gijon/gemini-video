"""Launch the desktop window or an isolated, credential-free simulation."""
import argparse


def main():
    parser = argparse.ArgumentParser(description="Gemini Video Playground · GTK 4")
    parser.add_argument("--offline-demo", action="store_true", help="abrir una simulación sin acceso a la red")
    parser.add_argument("--offline-smoke", action="store_true", help="probar GTK y la simulación y salir")
    args = parser.parse_args()
    from .application import run
    return run(demo=args.offline_demo or args.offline_smoke, smoke=args.offline_smoke)


if __name__ == "__main__":
    raise SystemExit(main())
