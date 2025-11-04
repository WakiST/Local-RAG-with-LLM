# LocalRAG.py 
import customtkinter as ctk
from tkinter import filedialog, messagebox, END
import http.client, json, threading, os
import zipfile
import xml.etree.ElementTree as ET
import csv
from pypdf import PdfReader
from styles import COLORS, FONTS, apply_styles

# ──────────────────────────────────────
# Конфиг
# ──────────────────────────────────────
MODEL = "qwen3:1.7b"
THINKING_MODE = True
CONTEXT_CHUNKS = []
CURRENT_FILE = None

# Иконки
THINK_ON_ICON = "💡"
THINK_OFF_ICON = "💡"

# Глобальная переменная для отмены
cancel_generation = threading.Event()

# Поддерживаемые форматы
SUPPORTED_FORMATS = [
    ("Text files", "*.txt"),
    ("Word documents", "*.docx"),
    ("CSV files", "*.csv"),
    ("Excel files", "*.xlsx"),
    ("PDF files", "*.pdf"),
    ("All files", "*.*")
]


# ──────────────────────────────────────
# 1. Загрузка файла (многоформатная)
# ──────────────────────────────────────
def load_file():
    global CONTEXT_CHUNKS, CURRENT_FILE 
    path = filedialog.askopenfilename(
        title="Выбери файл",
        filetypes=SUPPORTED_FORMATS
    )
    if not path:
        return

    try:
        text = ""
        ext = os.path.splitext(path)[1].lower()

        if ext == ".txt":
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()

        elif ext == ".docx":
            text = extract_text_from_docx(path)

        elif ext == ".csv":
            text = extract_text_from_csv(path)

        elif ext == ".xlsx":
            text = extract_text_from_xlsx(path)

        elif ext == ".pdf":
            text = extract_text_from_pdf(path)

        else:
            messagebox.showerror("Ошибка", "Неподдерживаемый формат!")
            return

        if not text.strip():
            messagebox.showwarning("Пустой файл", "Файл пустой или не содержит текста.")
            return

        CONTEXT_CHUNKS = chunk_text(text)
        CURRENT_FILE = os.path.basename(path)  

        app.status_label.configure(
            text=f" {os.path.basename(path)} ({len(CONTEXT_CHUNKS)} чанков)"
        )
        app.cancel_file_button.pack(side="left", padx=(8, 0))

    except Exception as e:
        messagebox.showerror("Ошибка", f"Не удалось загрузить файл:\n{e}")


def clear_file():
    global CONTEXT_CHUNKS, CURRENT_FILE
    CONTEXT_CHUNKS = []
    CURRENT_FILE = None  # ← СБРАСЫВАЕМ
    app.status_label.configure(text=" Файл не загружен")
    app.cancel_file_button.pack_forget()


# ──────────────────────────────────────
# 2. Чанкинг
# ──────────────────────────────────────
def chunk_text(text, size=500):
    chunks, i = [], 0
    while i < len(text):
        j = min(i + size, len(text))
        if j < len(text):
            dot = text.find(".", j)
            if dot != -1 and dot < j + 100:
                j = dot + 1
        chunk = text[i:j].strip()
        if chunk:
            chunks.append(chunk)
        i = j
    return chunks


# ──────────────────────────────────────
# 3. Извлечение текста из форматов
# ──────────────────────────────────────

def extract_text_from_docx(path):
    text = ""
    with zipfile.ZipFile(path) as docx:
        if "word/document.xml" not in docx.namelist():
            return ""
        xml_content = docx.read("word/document.xml")
        tree = ET.fromstring(xml_content)
        namespaces = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
        for paragraph in tree.iterfind('.//w:p', namespaces):
            texts = [node.text for node in paragraph.iterfind('.//w:t', namespaces) if node.text]
            if texts:
                text += ' '.join(texts) + "\n"
    return text


def extract_text_from_csv(path):
    text = ""
    with open(path, "r", encoding="utf-8", newline='') as f:
        reader = csv.reader(f)
        for row in reader:
            text += " | ".join([cell.strip() for cell in row if cell.strip()]) + "\n"
    return text


def extract_text_from_xlsx(path):
    text = ""
    with zipfile.ZipFile(path) as xlsx:
        if "xl/sharedStrings.xml" not in xlsx.namelist():
            return ""
        strings_xml = xlsx.read("xl/sharedStrings.xml")
        tree = ET.fromstring(strings_xml)
        shared_strings = [t.text for t in tree.findall('.//t') if t.text]

        for sheet_name in [n for n in xlsx.namelist() if n.startswith("xl/worksheets/") and n.endswith(".xml")]:
            sheet_xml = xlsx.read(sheet_name)
            sheet_tree = ET.fromstring(sheet_xml)
            for row in sheet_tree.iterfind('.//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row'):
                for cell in row.iterfind('.//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c'):
                    v = cell.find('.//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}v')
                    if v is not None and v.text:
                        val = shared_strings[int(v.text)] if v.text.isdigit() and int(v.text) < len(shared_strings) else v.text
                        text += val + "\t"
                text += "\n"
    return text

def extract_text_from_pdf(path):
    try:
        reader = PdfReader(path)
        text = ""
        for page in reader.pages:
            text += page.extract_text() + "\n"
        return text
    except:
        return ""

# ──────────────────────────────────────
# 4. УЛУЧШЕННЫЙ RETRIEVAL
# ──────────────────────────────────────
def retrieve_chunks(prompt, k=3):
    if not CONTEXT_CHUNKS:
        print("[RAG] Нет загруженного файла!")
        return ""

    # Fallback: если ничего не найдено — берём первые k чанков
    fallback_chunks = CONTEXT_CHUNKS[:k]

    prompt_lower = prompt.lower()
    words = [w for w in prompt_lower.replace("*", " ").replace("=", " ").split() if len(w) > 2]

    # Синонимы + ключевые слова
    syn = {
        "ньютон": ["ньютон", "newton", "f=ma", "сила"],
        "сила": ["сила", "f=", "ньютон"],
        "масса": ["масса", "m=", "килограмм"],
        "ускорение": ["ускорение", "a=", "м/с"],
        "формула": ["формула", "уравнение", "=", "f=", "m=", "a="],
        "расскажи": ["объясни", "опиши", "что", "как", "о чём"],
        "файл": ["файле", "документ", "текст"],
    }
    all_kw = words + [s for w in words for s in syn.get(w, [])]

    scored = []
    for idx, chunk in enumerate(CONTEXT_CHUNKS):
        chunk_lower = chunk.lower()
        score = sum(1 for kw in all_kw if kw in chunk_lower)
        if any(op in chunk for op in ["=", "*", "/", "+", "-"]):
            score += 1
        if score > 0:
            scored.append((score, idx, chunk))

    # Если ничего не найдено — возвращаем fallback
    if not scored:
        print(f"[RAG] Ничего не найдено. Возвращаю первые {k} чанков.")
        return "\n\n".join(fallback_chunks)

    scored.sort(reverse=True, key=lambda x: x[0])
    selected = [chunk for _, _, chunk in scored[:k]]
    print(f"[RAG] Найдено {len(selected)} релевантных чанков.")
    return "\n\n".join(selected)

# ──────────────────────────────────────
# 5. Обычное сообщение + ПОКАЗ ФАЙЛА
# ──────────────────────────────────────
def add_message(sender, text, role):
    global CURRENT_FILE

    bubble_color = COLORS["user_bubble"] if role == "user" else COLORS["bot_bubble"]
    bubble = ctk.CTkFrame(app.chat_frame, fg_color=bubble_color, corner_radius=16)
    
    if role == "user":
        bubble.pack(fill="x", padx=(20, 10), pady=(8, 4), anchor="e")
    else:
        bubble.pack(fill="x", padx=(10, 20), pady=(4, 8), anchor="w")

    # Имя отправителя
    name = ctk.CTkLabel(bubble, text=sender, font=FONTS["chat"], 
                       text_color=COLORS["text_secondary"])
    name.pack(anchor="w", padx=14, pady=(10, 4))

    # Текст сообщения
    txt = ctk.CTkTextbox(
        bubble, fg_color=bubble_color, text_color=COLORS["text_primary"],
        font=FONTS["chat"], wrap="word", height=30, border_width=0
    )
    txt.insert("1.0", text)
    if role != "bot":
        txt.configure(state="disabled")
    txt.pack(fill="both", expand=True, padx=14, pady=(0, 2))

    if role == "user":
        file_label = ctk.CTkLabel(
            bubble,
            text=f"Файл: {CURRENT_FILE if CURRENT_FILE else 'не прикреплён'}",
            font=("Segoe UI", 10),
            text_color="#9CA3AF"
        )
        file_label.pack(anchor="e", padx=14, pady=(0, 8))

    def auto_resize(event=None):
        lines = int(txt.index('end-1c').split('.')[0])
        new_height = max(40, lines * 22 + 20)
        txt.configure(height=new_height)
        app.chat_frame._parent_canvas.update_idletasks()

    auto_resize()
    txt.bind('<KeyRelease>', auto_resize)
    txt.bind('<<Modified>>', lambda e: app.after_idle(auto_resize))
    return txt


# ──────────────────────────────────────
# 6. Блок "Мои мысли..." (серый)
# ──────────────────────────────────────
def add_thinking_bubble():
    bubble = ctk.CTkFrame(
        app.chat_frame,
        fg_color="#374151",
        corner_radius=16
    )
    bubble.pack(fill="x", padx=(10, 20), pady=(0, 4), anchor="w")

    header = ctk.CTkLabel(
        bubble,
        text="💭 Мои мысли...",
        font=("Segoe UI", 13, "bold"),
        text_color="#9CA3AF"
    )
    header.pack(anchor="w", padx=14, pady=(12, 6))

    txt = ctk.CTkTextbox(
        bubble,
        fg_color="#374151",
        text_color="#D1D5DB",
        font=FONTS["chat"],
        wrap="word",
        height=30,
        border_width=0
    )
    txt.pack(fill="both", expand=True, padx=14, pady=(0, 10))

    def auto_resize(event=None):
        lines = int(txt.index('end-1c').split('.')[0])
        new_height = max(35, lines * 20 + 25)
        txt.configure(height=new_height)

    txt.bind('<<Modified>>', lambda e: app.after_idle(auto_resize))
    return txt


# ──────────────────────────────────────
# 7. Toggle thinking
# ──────────────────────────────────────
def toggle_thinking():
    global THINKING_MODE
    THINKING_MODE = not THINKING_MODE
    icon = THINK_ON_ICON if THINKING_MODE else THINK_OFF_ICON
    color = COLORS["accent"] if THINKING_MODE else COLORS["button_file"]
    app.think_button.configure(text=icon, fg_color=color)
    app.footer_label.configure(
        text=f"🚀 {MODEL}  |  💡 Thinking: {'ВКЛ' if THINKING_MODE else 'ВЫКЛ'}"
    )


# ──────────────────────────────────────
# 8. Генерация 
# ──────────────────────────────────────
def generate_response(prompt):
    global cancel_generation
    cancel_generation.clear()

    ctx = retrieve_chunks(prompt, k=3) 

    base_prompt = f"""📄 КОНТЕКСТ ИЗ ФАЙЛА (ИСПОЛЬЗУЙ ОБЯЗАТЕЛЬНО):
{ctx}

❓ ВОПРОС:
{prompt}

ИНСТРУКЦИЯ:
- ОТВЕЧАЙ ТОЛЬКО ПО КОНТЕКСТУ.
- ЕСЛИ НЕ ЗНАЕШЬ — СКАЖИ: "В файле нет точной информации."
- ОТВЕЧАЙ НА РУССКОМ, КРАТКО.
"""

    app.send_button.configure(
        text="⏹", fg_color="#dc2626", hover_color="#b91c1c",
        command=cancel_generation.set
    )

    try:
        if THINKING_MODE:
            thinking_prompt = base_prompt + "\n\n💭 Сначала подробно подумай шаг за шагом. НЕ ДАВАЙ ФИНАЛЬНЫЙ ОТВЕТ."
            thinking_box = add_thinking_bubble()
            stream_response(thinking_prompt, thinking_box, temp=0.3)
            if cancel_generation.is_set():
                thinking_box.insert("end", "\n\n[Прервано]")
                thinking_box.configure(state="disabled")
                return finalize_generation()

        final_prompt = base_prompt + "\n\n✅ Теперь дай КРАТКИЙ и ТОЧНЫЙ ответ."
        msg_box = add_message("🤖 Qwen3", "", "bot")
        stream_response(final_prompt, msg_box, temp=0.1)
        
        if cancel_generation.is_set():
            msg_box.insert("end", "\n\n[Ответ прерван]")
            msg_box.configure(state="disabled")

    except Exception as e:
        add_message("❌ Ошибка", str(e), "error")
    finally:
        finalize_generation()

# ──────────────────────────────────────
# 9. Универсальный стриминг
# ──────────────────────────────────────
def stream_response(prompt, textbox, temp=0.1):
    conn = http.client.HTTPConnection("localhost", 11434, timeout=300)
    payload = json.dumps({
        "model": MODEL, "prompt": prompt, "stream": True,
        "options": {"temperature": temp, "num_ctx": 4096}
    })
    conn.request("POST", "/api/generate", payload, {"Content-Type": "application/json"})
    resp = conn.getresponse()
    
    buffer = ""
    for line in resp:
        if cancel_generation.is_set():
            conn.close()
            return conn
        if not line.strip(): continue
        
        try:
            data = json.loads(line.decode())
            if "response" in data:
                token = data["response"]
                buffer += token
                if any(ch in token for ch in " \n.,!?:;"):
                    textbox.insert("end", buffer)
                    textbox.see("end")
                    app.update_idletasks()
                    buffer = ""
                    
                    lines = int(textbox.index('end-1c').split('.')[0])
                    textbox.configure(height=max(40, lines * 22 + 20))
            
            if data.get("done"):
                if buffer:
                    textbox.insert("end", buffer)
                textbox.configure(state="disabled")
                break
        except: continue
    
    conn.close()
    return conn


# ──────────────────────────────────────
# 10. Финализация
# ──────────────────────────────────────
def finalize_generation():
    app.send_button.configure(
        text="➤", fg_color=COLORS["button_send"], 
        hover_color="#16a34a", command=send_message, state="normal"
    )
    app.input_entry.configure(state="normal")


# ──────────────────────────────────────
# 11. Отправка
# ──────────────────────────────────────
def send_message():
    prompt = app.input_entry.get().strip()
    if not prompt: return
    
    app.input_entry.delete(0, END)
    add_message("👤 Вы", prompt, "user")
    app.input_entry.configure(state="disabled")
    
    threading.Thread(target=generate_response, args=(prompt,), daemon=True).start()


# ──────────────────────────────────────
# 12. Главное окно
# ──────────────────────────────────────
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("🤖 Qwen3 RAG с Thinking")
        self.geometry("1100x800")
        apply_styles(self)

        # Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=15)
        ctk.CTkLabel(header, text="🤖 Qwen3 RAG", 
                    font=("Segoe UI", 28, "bold"), 
                    text_color=COLORS["accent"]).pack()

        # Чат
        self.chat_frame = ctk.CTkScrollableFrame(
            self, fg_color=COLORS["bg_secondary"], 
            corner_radius=20
        )
        self.chat_frame.pack(fill="both", expand=True, padx=20, pady=(0, 15))

        # Статус файла
        self.status_label = ctk.CTkLabel(
            self, text="📄 Файл не загружен", 
            text_color=COLORS["text_secondary"], font=FONTS["chat"]
        )
        self.status_label.pack(pady=5)

        # Панель ввода
        input_panel = ctk.CTkFrame(self, fg_color=COLORS["bg_secondary"], corner_radius=20)
        input_panel.pack(fill="x", padx=20, pady=(0, 20))

        # Кнопки слева
        left_frame = ctk.CTkFrame(input_panel, fg_color="transparent")
        left_frame.pack(side="left", padx=15, pady=12)

        # 📎 Файл
        self.file_button = ctk.CTkButton(
            left_frame, text="📎", width=50, height=50, command=load_file,
            fg_color=COLORS["button_file"], hover_color="#4a5568",
            font=("Segoe UI", 18), corner_radius=25
        )
        self.file_button.pack(side="left", padx=(0, 8))

        # ❌ Отмена файла
        self.cancel_file_button = ctk.CTkButton(
            left_frame, text="❌", width=50, height=50, command=clear_file,
            fg_color="#dc2626", hover_color="#b91c1c",
            font=("Segoe UI", 18), corner_radius=25
        )

        # 💡 Thinking
        self.think_button = ctk.CTkButton(
            left_frame, text=THINK_ON_ICON, width=50, height=50, 
            command=toggle_thinking, fg_color=COLORS["accent"],
            hover_color="#3b82f6", font=("Segoe UI", 20), corner_radius=25
        )
        self.think_button.pack(side="left")

        # Ввод
        self.input_entry = ctk.CTkEntry(
            input_panel, height=50,
            placeholder_text="💭 Задай вопрос по файлу (например: 'формула Ньютона')...",
            font=FONTS["input"], corner_radius=25
        )
        self.input_entry.pack(side="left", fill="x", expand=True, padx=15)
        self.input_entry.bind("<Return>", lambda e: send_message())

        # ➤ Отправить
        self.send_button = ctk.CTkButton(
            input_panel, text="➤", width=60, height=50,
            fg_color=COLORS["button_send"], hover_color="#16a34a",
            command=send_message, font=("Segoe UI", 20, "bold"), corner_radius=25
        )
        self.send_button.pack(side="right", padx=15, pady=12)

        # Футер
        self.footer_label = ctk.CTkLabel(
            self, text=f"🚀 {MODEL}  |  💡 Thinking: {'ВКЛ' if THINKING_MODE else 'ВЫКЛ'}",
            text_color=COLORS["text_secondary"], font=FONTS["chat"]
        )
        self.footer_label.pack(pady=10)

    def check_ollama(self):
        try:
            conn = http.client.HTTPConnection("localhost", 11434, timeout=2)
            conn.request("GET", "/api/tags")
            conn.getresponse()
        except:
            messagebox.showerror("🚀 Ollama", "Запусти: **ollama serve**")
            self.quit()

# ──────────────────────────────────────
# Запуск
# ──────────────────────────────────────
if __name__ == "__main__":
    app = App()
    app.after(100, app.check_ollama)
    app.mainloop()