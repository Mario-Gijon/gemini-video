"""Launch the desktop window or an isolated, credential-free simulation."""
import argparse


def main():
    parser = argparse.ArgumentParser(description="Gemini Video Playground")
    parser.add_argument("--offline-demo", action="store_true", help="abrir una simulación sin acceso a la red")
    parser.add_argument("--offline-smoke", action="store_true", help="probar GTK y la simulación y salir")
    parser.add_argument("--gtk", action="store_true", help="abrir la interfaz GTK heredada")
    parser.add_argument("--webview", action="store_true", help="abrir la interfaz webview")
    parser.add_argument("--webview-demo", action="store_true", help="abrir webview en simulación sin conexión")
    parser.add_argument("--browser-demo", action="store_true", help="simulación sintética local en navegador (desarrollo)")
    args = parser.parse_args()
    if args.browser_demo:
        if args.offline_demo or args.offline_smoke or args.webview or args.webview_demo:
            parser.error("--browser-demo no se combina con otros modos")
        from .browser_demo import run
        return run()
    if not args.gtk and not args.offline_smoke and not args.offline_demo or args.webview or args.webview_demo:
        if args.offline_smoke:
            parser.error("--offline-smoke corresponde a GTK; usa el smoke RV2")
        from .webview_app import run
        return run(demo=args.offline_demo or args.webview_demo)
    from .application import run
    return run(demo=args.offline_demo or args.offline_smoke, smoke=args.offline_smoke)


if __name__ == "__main__":
    raise SystemExit(main())
