# styles.py
import customtkinter as ctk

# Тёмная тема (как в Grok)
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# ──────────────────────────────────────
# Цвета
# ──────────────────────────────────────
COLORS = {
    "bg_primary":   "#0f0f23",   # основной фон
    "bg_secondary": "#161b22",   # фон чата / панели ввода
    "text_primary": "#ffffff",
    "text_secondary":"#8b949e",
    "accent":       "#58a6ff",   # thinking / ссылки
    "user_bubble":  "#1f6feb",
    "bot_bubble":   "#21262d",
    "button_send":  "#238636",
    "button_file":  "#30363d",
    "warning":      "#ffa657",
    "error":        "#f85149"
}

# ──────────────────────────────────────
# Шрифты
# ──────────────────────────────────────
FONTS = {
    "title": ("Segoe UI", 16, "bold"),
    "chat":  ("Segoe UI", 11),
    "input": ("Segoe UI", 12),
    "button":("Segoe UI", 11, "bold")
}

# ──────────────────────────────────────
# Применение стилей к главному окну
# ──────────────────────────────────────
def apply_styles(app):
    app.configure(fg_color=COLORS["bg_primary"])