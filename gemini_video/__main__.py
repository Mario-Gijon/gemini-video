"""Launch the desktop window or an isolated, credential-free simulation."""
import argparse


def main():
    parser = argparse.ArgumentParser(description="Gemini Video Playground")
    parser.add_argument("--offline-demo", action="store_true", help="abrir una simulación sin acceso a la red")
    parser.add_argument("--offline-smoke", action="store_true", help="probar GTK y la simulación y salir")
    parser.add_argument("--webview", action="store_true", help="abrir la interfaz webview")
    parser.add_argument("--webview-demo", action="store_true", help="abrir webview en simulación sin conexión")
    args = parser.parse_args()
    if args.webview or args.webview_demo:
        if args.offline_smoke:
            parser.error("--offline-smoke corresponde a GTK; usa el smoke RV2")
        from .webview_app import run
        return run(demo=args.offline_demo or args.webview_demo)
    from .application import run
    return run(demo=args.offline_demo or args.offline_smoke, smoke=args.offline_smoke)


if __name__ == "__main__":
    raise SystemExit(main())
