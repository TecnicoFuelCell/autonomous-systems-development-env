"""One map from semantic names to Fluent UI System Icons (bundled with FluentQt)."""

ICONS = {
    "dashboard": "home",
    "workspace": "folder",
    "docker": "cube",
    "shortcuts": "window_console",
    "activity": "history",
    "settings": "settings",
    "theme_dark": "weather_moon",
    "theme_light": "weather_sunny",
    "text_size": "text_font_size",
    "back": "arrow_left",
    "copy": "copy",
    "save": "save",
    "stop": "stop",
    "retry": "arrow_clockwise",
    "add": "add",
    "delete": "delete",
    "browse": "folder_open",
    "enter": "arrow_enter",
    "output": "window_console",
    "timer": "timer",
    "desktop": "desktop",
    "import": "arrow_import",
    "export": "arrow_export",
    "start": "play",
    "reset": "arrow_reset",
    "open": "open",
    "chevron_down": "chevron_down",
    "chevron_up": "chevron_up",
    "folder": "folder",
    "repo": "branch",
    "alias": "keyboard",
    "launcher": "window_new",
    "info": "info",
    "update": "arrow_download",
}

# status -> (icon, color token)
STATUS = {
    "done": ("checkmark_circle", "systemSuccess"),
    "warning": ("warning", "systemCaution"),
    "failed": ("dismiss_circle", "systemCritical"),
    "interrupted": ("warning", "systemCaution"),
    "blocked": ("subtract_circle", "textTertiary"),
    "waiting": ("circle", "textTertiary"),
    "info": ("info", "systemInfo"),
}


def glyph(name: str) -> str:
    return f"ic_fluent_{ICONS.get(name, name)}_20_regular"
