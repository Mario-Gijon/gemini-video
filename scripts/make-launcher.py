"""Print an unregistered desktop entry for this checkout."""
from pathlib import Path

root = Path(__file__).resolve().parent.parent
interpreter = root / ".venv/bin/python"
if not interpreter.is_file():
    raise SystemExit("Project interpreter not found.")
if any(c in str(root) for c in "\n\r\0"):
    raise SystemExit("Unsupported project path.")

def desktop_string(value):
    return str(value).replace("\\", "\\\\")

def exec_argument(value):
    value = str(value).replace("%", "%%")
    for char in ("\\", '"', "`", "$"):
        value = value.replace(char, "\\" + char)
    return '"' + desktop_string(value) + '"'

print("[Desktop Entry]")
print("Type=Application")
print("Name=Gemini Video Playground")
print("Comment=Analizar vídeos con Gemini")
print("Exec=" + exec_argument(interpreter) + " -m gemini_video")
print("Path=" + desktop_string(root))
print("Terminal=false")
print("Categories=AudioVideo;Video;")
