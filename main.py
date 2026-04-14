import sys
import json
import requests
import threading
import asyncio
import edge_tts
import tempfile
import os
import ctypes
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from PIL import Image, ImageTk

# --- Instellingen (Globaal) ---
CHARACTER = "ijsbeer"
MODEL = "llama3.2:3b"
IMAGE_SIZE = 200 # Standaard grootte

# Transparante kleur voor Tkinter op Windows
TRANSPARENT_COLOR = "#000001" 

# --- TTS ---
def speak(text, on_start=None):
    """Genereert TTS en roept 'on_start' aan exact op het moment dat het afspelen begint."""
    def _speak():
        try:
            text_clean = text.strip()
            if not text_clean:
                return
            tmp = os.path.join(tempfile.gettempdir(), "baymax_tts.mp3")
            
            asyncio.run(edge_tts.Communicate(text_clean, "nl-NL-ColetteNeural").save(tmp))
            
            if on_start:
                on_start()
                
            ctypes.windll.winmm.mciSendStringW(f'open "{tmp}" type mpegvideo alias baymax_audio', None, 0, 0)
            ctypes.windll.winmm.mciSendStringW('play baymax_audio wait', None, 0, 0)
            ctypes.windll.winmm.mciSendStringW('close baymax_audio', None, 0, 0)
        except Exception as e:
            print(f"TTS fout: {e}")
            if on_start:
                on_start()
                
    threading.Thread(target=_speak, daemon=True).start()

# --- AI Worker (op thread) ---
def ask_ai(user_input, history, char_type, char_name, callback):
    """Asynchrone AI-werker die een API-aanroep doet."""
    def _ask():
        # Dynamische prompt maken op basis van instellingen
        naam_instructie = f"Je bent een {char_type} en je naam is {char_name}. Gedraag je als dat karakter." if char_name else f"Je bent een {char_type}. Gedraag je als dat karakter."
        
        system_prompt = f"""Reageer ALLEEN met JSON. Geen andere tekst.
Formaat: {{"mood": "neutral", "message": "tekst"}}
Kies een passende mood (bijv. neutral, happy, goofy). Antwoord in het Nederlands. Max 1 zin.
{naam_instructie}""".strip()

        messages = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_input})

        try:
            response = requests.post(
                "http://localhost:11434/api/chat",
                json={
                    "model": MODEL,
                    "messages": messages,
                    "stream": False,
                    "keep_alive": "30m",
                    "options": {"num_predict": 200, "temperature": 0.7, "num_ctx": 2048},
                },
                timeout=60,
            )
            raw = response.json()["message"]["content"]
            try:
                start = raw.find("{")
                end = raw.rfind("}") + 1
                if start == -1 or end <= start:
                    raise ValueError("Geen JSON")
                data = json.loads(raw[start:end])
                mood = data.get("mood", "neutral").lower()
                message = data.get("message", "")
            except (json.JSONDecodeError, ValueError):
                mood = "neutral"
                marker = '"message": "'
                idx = raw.find(marker)
                message = raw[idx + len(marker):].rstrip('"}').strip() if idx != -1 else raw.strip()

            callback(mood, message)
        except Exception as e:
            print(f"[AI] Error: {e}")
            callback("neutral", f"Oeps: {e}")

    threading.Thread(target=_ask, daemon=True).start()

# --- Companion App ---
class CompanionApp:
    def __init__(self):
        self.history = []
        
        # Karakter & Mood state
        self.mood_frames = {}   
        self.frame_delays = {}  
        
        self.char_index = 0
        self.frame_delay = 100
        
        # Actieve instellingen
        self.current_char = CHARACTER
        self.current_name = "" # Nieuw: naam van het karakter
        self.current_size = IMAGE_SIZE
        self.current_mood = "neutral" 

        # Vaste positie op het scherm
        self.char_screen_x = 300 
        self.char_screen_y = 300

        # Typewriter & Idle state
        self.is_typing = False
        self.target_text = "Hoi! Klik rechts om te praten."
        self.bubble_text = self.target_text
        self.type_index = 0
        self.idle_timer = None

        # Hoofd venster
        self.root = tk.Tk()
        self.root.title("Companion Bear")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=TRANSPARENT_COLOR)
        self.root.attributes("-transparentcolor", TRANSPARENT_COLOR) 

        # Canvas
        self.canvas = tk.Canvas(self.root, bg=TRANSPARENT_COLOR, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)

        self.load_character_images()

        # Teken alles & Start animatie
        self.redraw()
        self.reset_idle_timer()
        self.animate_karakter()

        # Controls
        self.drag_data = {"x": 0, "y": 0}
        self.canvas.bind("<Button-1>", self.on_drag_start)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<Button-3>", self.on_right_click) 
        self.canvas.bind("<Button-2>", self.on_middle_click) 

        self.input_win = None
        self.settings_win = None

        print("[APP] Companion gestart!")
        self.root.mainloop()

    def load_character_images(self):
        self.mood_frames = {}
        self.frame_delays = {}
        self.new_w, self.new_h = self.current_size, self.current_size
        
        char_dir = f"assets/{self.current_char}"
        prefix = f"{self.current_char}-"

        if os.path.exists(char_dir):
            for filename in os.listdir(char_dir):
                if filename.startswith(prefix):
                    mood_ext = filename[len(prefix):]
                    mood = os.path.splitext(mood_ext)[0].lower()
                    
                    file_path = os.path.join(char_dir, filename)
                    try:
                        img = Image.open(file_path)
                        
                        if self.new_w == self.current_size:
                            w, h = img.size
                            ratio = min(self.current_size / w, self.current_size / h)
                            self.new_w, self.new_h = int(w * ratio), int(h * ratio)

                        frames = []
                        if filename.lower().endswith(".gif"):
                            try:
                                frame_count = 0
                                while True:
                                    frame = img.copy().convert("RGBA").resize((self.new_w, self.new_h), Image.LANCZOS)
                                    frames.append(ImageTk.PhotoImage(frame))
                                    frame_count += 1
                                    img.seek(frame_count)
                            except EOFError:
                                pass
                            
                            self.frame_delays[mood] = img.info.get('duration', 100)
                        else:
                            frame = img.convert("RGBA").resize((self.new_w, self.new_h), Image.LANCZOS)
                            frames.append(ImageTk.PhotoImage(frame))
                            self.frame_delays[mood] = 100

                        self.mood_frames[mood] = frames
                    except Exception as e:
                        print(f"[Fout] Kon bestand {filename} niet laden: {e}")

    # --- Animatie Logica ---
    def animate_karakter(self):
        active_key = "praten" if (self.is_typing and "praten" in self.mood_frames) else self.current_mood
        
        if active_key not in self.mood_frames and "neutral" in self.mood_frames:
            active_key = "neutral"

        if active_key in self.mood_frames and len(self.mood_frames[active_key]) > 1:
            self.char_index = (self.char_index + 1) % len(self.mood_frames[active_key])
            self.frame_delay = self.frame_delays.get(active_key, 100)
            self.redraw()
            
        self.root.after(self.frame_delay, self.animate_karakter)

    def reset_idle_timer(self):
        if self.idle_timer:
            self.root.after_cancel(self.idle_timer)
        self.idle_timer = self.root.after(8000, self.hide_bubble)

    def hide_bubble(self):
        self.target_text = ""
        self.bubble_text = ""
        self.current_mood = "neutral"
        self.redraw()

    # --- Visueel ---
    def redraw(self):
        self.canvas.delete("all")
        show_bubble = bool(self.target_text or self.bubble_text)

        bubble_font = tkfont.Font(family="Segoe UI", size=10)
        padding = 14
        max_text_w = 200
        
        if show_bubble:
            text_to_measure = self.target_text if self.is_typing else self.bubble_text
            wrapped_measure = self.wrap_text(text_to_measure, bubble_font, max_text_w)
            lines = wrapped_measure.split("\n")
            line_h = bubble_font.metrics("linespace")
            text_h = line_h * len(lines)
            bubble_w = max_text_w + padding * 2
            bubble_h = max(50, text_h + padding * 2)
            arrow_h = 14
        else:
            bubble_w, bubble_h, arrow_h = 0, 0, 0

        char_x = 10
        char_y = (bubble_h + arrow_h + 2) if show_bubble else 10

        curr_w = self.new_w if self.mood_frames else self.current_size
        curr_h = self.new_h if self.mood_frames else self.current_size

        total_w = char_x + curr_w + bubble_w + 10
        total_h = char_y + curr_h + 10
        
        win_x = int(self.char_screen_x - char_x)
        win_y = int(self.char_screen_y - char_y)
        
        self.root.geometry(f"{total_w}x{total_h}+{win_x}+{win_y}")
        self.canvas.config(width=total_w, height=total_h)

        active_key = "praten" if (self.is_typing and "praten" in self.mood_frames) else self.current_mood
        
        if active_key not in self.mood_frames:
            active_key = "neutral"
        if active_key not in self.mood_frames and self.mood_frames:
            active_key = list(self.mood_frames.keys())[0]
            
        if active_key in self.mood_frames:
            frames = self.mood_frames[active_key]
            safe_index = self.char_index % len(frames)
            current_image = frames[safe_index]
            self.canvas.create_image(char_x, char_y, anchor="nw", image=current_image)

        if show_bubble:
            bx = char_x + int(curr_w * 0.55) 
            bx = max(char_x + 30, bx)
            by = 5

            r = 12
            x1, y1 = bx, by
            x2, y2 = bx + bubble_w, by + bubble_h
            self.round_rect(x1, y1, x2, y2, r, fill="white", outline="#bbb", width=2)
            
            ax = x1 + 25
            ay = y2
            self.canvas.create_polygon(
                ax, ay, ax - 16, ay + arrow_h, ax + 16, ay,
                fill="white", outline="#bbb", width=2
            )
            self.canvas.create_line(ax + 1, ay, ax + 15, ay, fill="white", width=3)
            
            wrapped_display = self.wrap_text(self.bubble_text, bubble_font, max_text_w)
            self.canvas.create_text(
                x1 + padding, y1 + padding, anchor="nw", text=wrapped_display,
                font=bubble_font, fill="#333", width=max_text_w
            )

    def round_rect(self, x1, y1, x2, y2, r, **kwargs):
        points = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1, x1 + r, y1,
        ]
        self.canvas.create_polygon(points, smooth=True, **kwargs)

    def wrap_text(self, text, font_obj, max_width):
        words = text.split()
        lines = []
        current = ""
        for word in words:
            test = f"{current} {word}".strip()
            if font_obj.measure(test) <= max_width:
                current = test
            else:
                if current: lines.append(current)
                current = word
        if current: lines.append(current)
        return "\n".join(lines)

    # --- Typewriter & Sync Logica ---
    def start_typing(self):
        self.bubble_text = ""
        self.type_index = 0
        self.is_typing = True
        self.char_index = 0 
        if self.idle_timer:
            self.root.after_cancel(self.idle_timer)
        self._type_next_char()

    def _type_next_char(self):
        if not self.is_typing: 
            return
        if self.type_index < len(self.target_text):
            self.bubble_text += self.target_text[self.type_index]
            self.type_index += 1
            self.redraw()
            char = self.bubble_text[-1]
            delay = 400 if char in ".!?" else 200 if char in ",;" else 60
            self.root.after(delay, self._type_next_char)
        else:
            self.is_typing = False
            self.char_index = 0 
            self.redraw()
            self.reset_idle_timer()

    # --- Events & Slepen ---
    def on_drag_start(self, event):
        self.drag_data["x"] = event.x
        self.drag_data["y"] = event.y

    def on_drag(self, event):
        dx = event.x - self.drag_data["x"]
        dy = event.y - self.drag_data["y"]
        self.char_screen_x += dx
        self.char_screen_y += dy
        
        x = self.root.winfo_x() + dx
        y = self.root.winfo_y() + dy
        self.root.geometry(f"+{x}+{y}")

    # --- Chat Menu ---
    def on_right_click(self, event):
        if self.input_win and self.input_win.winfo_exists():
            self.input_win.destroy()

        self.input_win = tk.Toplevel(self.root)
        self.input_win.overrideredirect(True)
        self.input_win.attributes("-topmost", True)
        
        bg_color, entry_bg = "#2b2d31", "#1e1f22"
        self.input_win.configure(bg=bg_color, highlightthickness=1, highlightbackground="#5865f2")

        wx = self.root.winfo_x() + self.root.winfo_width() // 2 - 160
        wy = self.root.winfo_y() + self.root.winfo_height() + 5
        self.input_win.geometry(f"320x75+{wx}+{wy}")

        display_name = self.current_name if self.current_name else self.current_char
        lbl = tk.Label(self.input_win, text=f"💬 Wat wil je {display_name} vragen?", font=("Segoe UI", 9, "bold"), bg=bg_color, fg="#b5bac1")
        lbl.pack(pady=(6, 2), anchor="w", padx=10)

        entry = tk.Entry(self.input_win, font=("Segoe UI", 11), bd=0, highlightthickness=0, bg=entry_bg, fg="white", insertbackground="white")
        entry.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        entry.focus_set()
        entry.bind("<Return>", lambda e: self.on_submit(entry))
        entry.bind("<Escape>", lambda e: self.input_win.destroy())
        
        if self.idle_timer: self.root.after_cancel(self.idle_timer)

    def on_submit(self, entry):
        text = entry.get().strip()
        if self.input_win: self.input_win.destroy()
        if not text:
            self.reset_idle_timer()
            return

        self.is_typing = False 
        self.current_mood = "neutral" 
        ctypes.windll.winmm.mciSendStringW('close baymax_audio', None, 0, 0)
        self.target_text = "Even denken..."
        self.bubble_text = "Even denken..."
        self.redraw()
        
        # Geef char_type en char_name door aan de AI
        ask_ai(text, self.history, self.current_char, self.current_name, lambda mood, msg: self.root.after(0, self.on_response, mood, msg))

    def on_response(self, mood, message):
        self.current_mood = mood if mood else "neutral"
        self.char_index = 0 
        
        self.target_text = message
        self.bubble_text = "..." 
        self.is_typing = True 
        self.redraw()
        self.history.append({"role": "assistant", "content": message})
        if len(self.history) > 20: self.history = self.history[-20:]
        if message:
            speak(message, on_start=lambda: self.root.after(0, self.start_typing))
        else:
            self.is_typing = False
            self.reset_idle_timer()

    # --- Instellingen Menu ---
    def on_middle_click(self, event):
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.focus()
            return

        self.settings_win = tk.Toplevel(self.root)
        self.settings_win.title("Instellingen")
        self.settings_win.geometry("500x320") 
        self.settings_win.attributes("-topmost", True)
        
        bg_main, bg_nav, fg_text, accent = "#2b2d31", "#1e1f22", "#dbdee1", "#5865f2"
        self.settings_win.configure(bg=bg_main)

        nav_frame = tk.Frame(self.settings_win, bg=bg_nav, width=150)
        nav_frame.pack(side="left", fill="y")
        content_frame = tk.Frame(self.settings_win, bg=bg_main)
        content_frame.pack(side="right", fill="both", expand=True, padx=20, pady=20)

        tk.Label(nav_frame, text="Instellingen", font=("Segoe UI", 12, "bold"), bg=bg_nav, fg="white").pack(pady=20)

        def show_tab(tab_name):
            for widget in content_frame.winfo_children():
                widget.destroy()
            
            tk.Label(content_frame, text=tab_name, font=("Segoe UI", 14, "bold"), bg=bg_main, fg="white").pack(anchor="w", pady=(0, 20))

            if tab_name == "Personalisatie":
                # Karakter selectie
                tk.Label(content_frame, text="Kies je karakter:", font=("Segoe UI", 10), bg=bg_main, fg=fg_text).pack(anchor="w", pady=(0, 5))
                char_var = tk.StringVar(value=self.current_char)
                char_dropdown = ttk.Combobox(content_frame, textvariable=char_var, values=["ijsbeer", "cameleon"], state="readonly")
                char_dropdown.pack(anchor="w", fill="x")

                # Naamgeving invoer (Nieuw)
                tk.Label(content_frame, text="Naam van karakter:", font=("Segoe UI", 10), bg=bg_main, fg=fg_text).pack(anchor="w", pady=(15, 5))
                name_entry = tk.Entry(content_frame, font=("Segoe UI", 10), bg="#1e1f22", fg="white", bd=1, relief="flat", insertbackground="white")
                name_entry.insert(0, self.current_name)
                name_entry.pack(anchor="w", fill="x", ipady=3)

                def save_pers():
                    self.current_char = char_var.get()
                    self.current_name = name_entry.get().strip() # Sla naam op
                    self.current_mood = "neutral"
                    self.char_index = 0
                    self.load_character_images()
                    self.redraw()

                tk.Button(content_frame, text="Toepassen", bg=accent, fg="white", bd=0, padx=10, pady=5, font=("Segoe UI", 9, "bold"), command=save_pers).pack(anchor="w", pady=15)

            elif tab_name == "Applicatie":
                tk.Label(content_frame, text="Grootte van karakter:", font=("Segoe UI", 10), bg=bg_main, fg=fg_text).pack(anchor="w", pady=(0, 5))
                
                size_var = tk.IntVar(value=self.current_size)
                size_slider = tk.Scale(content_frame, from_=100, to=400, orient="horizontal", variable=size_var, bg=bg_main, fg="white", highlightthickness=0, length=200)
                size_slider.pack(anchor="w")

                def save_size():
                    self.current_size = size_var.get()
                    self.load_character_images()
                    self.redraw()

                tk.Button(content_frame, text="Toepassen", bg=accent, fg="white", bd=0, padx=10, pady=5, font=("Segoe UI", 9, "bold"), command=save_size).pack(anchor="w", pady=15)
                
            elif tab_name == "Welzijn":
                tk.Label(content_frame, text="Hier kun je later functies toevoegen\nvoor pauzes, ademhaling of reminders.", font=("Segoe UI", 10, "italic"), bg=bg_main, fg="#8e9297", justify="left").pack(anchor="w", pady=(0, 5))
                
            elif tab_name == "Extra":
                tk.Label(content_frame, text="Hier is ruimte voor extra functies,\nzoals API keys of geavanceerde AI instellingen.", font=("Segoe UI", 10, "italic"), bg=bg_main, fg="#8e9297", justify="left").pack(anchor="w", pady=(0, 5))


        btn_pers = tk.Button(nav_frame, text="Personalisatie", bg=bg_nav, fg=fg_text, bd=0, activebackground="#3f4147", activeforeground="white", command=lambda: show_tab("Personalisatie"))
        btn_pers.pack(fill="x", pady=2, ipady=5)
        
        btn_app = tk.Button(nav_frame, text="Applicatie", bg=bg_nav, fg=fg_text, bd=0, activebackground="#3f4147", activeforeground="white", command=lambda: show_tab("Applicatie"))
        btn_app.pack(fill="x", pady=2, ipady=5)

        btn_welzijn = tk.Button(nav_frame, text="Welzijn", bg=bg_nav, fg=fg_text, bd=0, activebackground="#3f4147", activeforeground="white", command=lambda: show_tab("Welzijn"))
        btn_welzijn.pack(fill="x", pady=2, ipady=5)
        
        btn_extra = tk.Button(nav_frame, text="Extra", bg=bg_nav, fg=fg_text, bd=0, activebackground="#3f4147", activeforeground="white", command=lambda: show_tab("Extra"))
        btn_extra.pack(fill="x", pady=2, ipady=5)

        show_tab("Personalisatie")

if __name__ == "__main__":
    CompanionApp()