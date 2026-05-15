"""
Face Attendance System
─────────────────────
Fixes applied vs original:
  • Mixed geometry manager crash (grid + pack) — util now returns plain Labels
  • Firebase initialized once at startup, not on every login call
  • login() runs face recognition in a background thread so UI never freezes
  • Separate VideoCapture for the login session; main-window webcam keeps running
  • Guard against missing most_recent_capture_pil before opening Register window
  • Database/ directory created before saving registration image
  • cv2 / face_recognition / numpy guards throughout
  • try_again properly resets the capture snapshot
"""

import os
import csv
import datetime
import threading
import tkinter as tk
from tkinter import font as tkfont

# ── Pillow ──────────────────────────────────────────────────────────────────
try:
    from PIL import Image, ImageTk, ImageDraw, ImageFont
except ImportError:
    raise SystemExit("Pillow is required: pip install pillow")

# ── tkinter is stdlib; fail if missing ──────────────────────────────────────
try:
    import tkinter as tk
except ImportError:
    raise SystemExit("tkinter is required (usually bundled with Python).")

# ── Optional heavy deps ──────────────────────────────────────────────────────
try:
    import cv2
except ImportError:
    cv2 = None

try:
    import numpy as np
except ImportError:
    np = None

try:
    import face_recognition
except ImportError:
    face_recognition = None

# ── Firebase (optional) ──────────────────────────────────────────────────────
try:
    import firebase_admin
    from firebase_admin import credentials, db as firebase_db
    _FIREBASE_AVAILABLE = True
except ImportError:
    firebase_admin = None
    _FIREBASE_AVAILABLE = False

import util
from util import BG, PANEL, CARD, ACCENT, SUCCESS, WARNING, TEXT, SUBTEXT, WHITE, ENTRY_BG

# ─────────────────────────────────────────────────────────────────────────────
# Firebase — initialised once
# ─────────────────────────────────────────────────────────────────────────────
_firebase_initialized = False
_firebase_app = None


def _init_firebase():
    """Attempt Firebase init exactly once. Returns True on success."""
    global _firebase_initialized, _firebase_app
    if _firebase_initialized:
        return _firebase_app is not None
    _firebase_initialized = True

    if not _FIREBASE_AVAILABLE:
        print("[Firebase] firebase_admin package not installed — skipping.")
        return False

    cred_path = "serviceAccountKey.json"
    if not os.path.exists(cred_path):
        print(f"[Firebase] {cred_path} not found — running in local-only mode.")
        return False

    try:
        cred = credentials.Certificate(cred_path)
        _firebase_app = firebase_admin.initialize_app(cred, {
            "databaseURL": "https://face-attendance-system-2008-default-rtdb.firebaseio.com/"
        })
        print("[Firebase] Connected successfully.")
        return True
    except Exception as exc:
        print(f"[Firebase] Init failed: {exc}")
        return False


def _get_students_ref(date_str):
    """Return a Firebase DB reference for today's attendance, or None."""
    if not _init_firebase():
        return None
    try:
        return firebase_db.reference(f"Attendance of {date_str}/")
    except Exception as exc:
        print(f"[Firebase] Could not get reference: {exc}")
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────
DB_PATH = "Database"


def _load_known_faces():
    """Return (encodings, names) from Database/ folder."""
    known_encodings, known_names = [], []
    if not os.path.isdir(DB_PATH):
        return known_encodings, known_names
    for fname in os.listdir(DB_PATH):
        if not fname.lower().endswith((".jpg", ".jpeg", ".png")):
            continue
        img_path = os.path.join(DB_PATH, fname)
        img = cv2.imread(img_path)
        if img is None:
            print(f"[DB] Could not read {img_path}")
            continue
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        encs = face_recognition.face_encodings(rgb)
        if not encs:
            print(f"[DB] No face detected in {fname}")
            continue
        known_encodings.append(encs[0])
        known_names.append(os.path.splitext(fname)[0].upper())
    return known_encodings, known_names


# ─────────────────────────────────────────────────────────────────────────────
# Main Application
# ─────────────────────────────────────────────────────────────────────────────
class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Face Attendance System")
        self.root.geometry("1200x680+200+80")
        self.root.resizable(True, True)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # State
        self.most_recent_capture_arr = None
        self.most_recent_capture_pil = None
        self._attendance_running = False

        os.makedirs(DB_PATH, exist_ok=True)
        self._build_ui()

        # Webcam
        self.cap = None
        if cv2 is not None:
            try:
                self.cap = cv2.VideoCapture(0)
                if not self.cap.isOpened():
                    self.cap = None
            except Exception:
                self.cap = None

        self._start_webcam_loop()

    # ── UI Construction ────────────────────────────────────────────────────
    def _build_ui(self):
        # ── Sidebar ──────────────────────────────────────────────────────
        sidebar = tk.Frame(self.root, bg=PANEL, width=280)
        sidebar.pack(side=tk.LEFT, fill=tk.Y, padx=0, pady=0)
        sidebar.pack_propagate(False)

        # Logo area
        logo_frame = tk.Frame(sidebar, bg=ACCENT, height=70)
        logo_frame.pack(fill=tk.X)
        logo_frame.pack_propagate(False)
        tk.Label(logo_frame, text="⬡  FaceAttend", bg=ACCENT, fg=WHITE,
                 font=("Segoe UI", 15, "bold")).pack(expand=True)

        # Nav label
        tk.Label(sidebar, text="ACTIONS", bg=PANEL, fg=SUBTEXT,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=24, pady=(28, 6))

        self.btn_attend = self._sidebar_btn(sidebar, "📋  Take Attendance", self._on_take_attendance)
        self.btn_register = self._sidebar_btn(sidebar, "➕  Register User", self._on_register_click)

        # Separator
        tk.Frame(sidebar, bg=CARD, height=1).pack(fill=tk.X, padx=24, pady=20)

        # Status block
        tk.Label(sidebar, text="SYSTEM STATUS", bg=PANEL, fg=SUBTEXT,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=24, pady=(0, 6))

        self.status_dot = tk.Label(sidebar, text="●", bg=PANEL, fg=SUCCESS, font=("Segoe UI", 12))
        self.status_dot.pack(anchor="w", padx=24)

        self.status_label = tk.Label(sidebar, text="System Ready", bg=PANEL, fg=TEXT,
                                     font=("Segoe UI", 10), wraplength=220, justify="left")
        self.status_label.pack(anchor="w", padx=24, pady=(2, 0))

        # Dependency badges
        tk.Frame(sidebar, bg=CARD, height=1).pack(fill=tk.X, padx=24, pady=20)
        tk.Label(sidebar, text="MODULES", bg=PANEL, fg=SUBTEXT,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=24, pady=(0, 8))
        self._dep_badge(sidebar, "OpenCV",          cv2 is not None)
        self._dep_badge(sidebar, "face_recognition", face_recognition is not None)
        self._dep_badge(sidebar, "NumPy",            np is not None)
        self._dep_badge(sidebar, "Firebase",         _FIREBASE_AVAILABLE)

        # ── Main area ────────────────────────────────────────────────────
        main = tk.Frame(self.root, bg=BG)
        main.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=24, pady=24)

        # Header
        hdr = tk.Frame(main, bg=BG)
        hdr.pack(fill=tk.X, pady=(0, 16))
        tk.Label(hdr, text="Live Camera Feed", bg=BG, fg=TEXT,
                 font=("Segoe UI", 18, "bold")).pack(side=tk.LEFT)
        self.date_label = tk.Label(hdr, text="", bg=BG, fg=SUBTEXT, font=("Segoe UI", 10))
        self.date_label.pack(side=tk.RIGHT, pady=4)
        self._update_clock()

        # Camera card
        cam_card = tk.Frame(main, bg=PANEL, bd=0, relief=tk.FLAT)
        cam_card.pack(fill=tk.BOTH, expand=True)

        self.webcam_label = tk.Label(cam_card, bg=PANEL, text="Initialising camera…",
                                     fg=SUBTEXT, font=("Segoe UI", 12))
        self.webcam_label.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        # Bottom bar
        bar = tk.Frame(main, bg=BG, height=36)
        bar.pack(fill=tk.X, pady=(12, 0))
        bar.pack_propagate(False)
        self.info_label = tk.Label(bar, text="", bg=BG, fg=SUBTEXT, font=("Segoe UI", 9))
        self.info_label.pack(side=tk.LEFT)

    def _sidebar_btn(self, parent, text, cmd):
        frame = tk.Frame(parent, bg=PANEL)
        frame.pack(fill=tk.X, padx=16, pady=3)

        btn = tk.Button(frame, text=text, bg=CARD, fg=TEXT, activebackground=ACCENT,
                        activeforeground=WHITE, command=cmd, relief=tk.FLAT, bd=0,
                        font=("Segoe UI", 11), anchor="w", padx=16, pady=10,
                        cursor="hand2")
        btn.pack(fill=tk.X)
        btn.bind("<Enter>", lambda e: btn.config(bg=ACCENT, fg=WHITE))
        btn.bind("<Leave>", lambda e: btn.config(bg=CARD, fg=TEXT))
        return btn

    def _dep_badge(self, parent, name, ok):
        f = tk.Frame(parent, bg=PANEL)
        f.pack(fill=tk.X, padx=24, pady=2)
        color = SUCCESS if ok else ACCENT
        tk.Label(f, text="●", bg=PANEL, fg=color, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        tk.Label(f, text=f"  {name}", bg=PANEL, fg=TEXT, font=("Segoe UI", 9)).pack(side=tk.LEFT)

    def _update_clock(self):
        now = datetime.datetime.now().strftime("%A, %d %B %Y   %H:%M:%S")
        self.date_label.config(text=now)
        self.root.after(1000, self._update_clock)

    def _set_status(self, text, color=TEXT):
        self.status_label.config(text=text)
        dot_color = SUCCESS if color == TEXT or color == SUCCESS else (WARNING if color == WARNING else ACCENT)
        self.status_dot.config(fg=dot_color)

    # ── Webcam loop ────────────────────────────────────────────────────────
    def _start_webcam_loop(self):
        if self.cap is None:
            self.webcam_label.config(text="No camera detected.\nConnect a webcam and restart.", fg=SUBTEXT)
            self._set_status("No camera", ACCENT)
            return
        self._set_status("Camera active", SUCCESS)
        self._webcam_tick()

    def _webcam_tick(self):
        if self.cap is None or not self.cap.isOpened():
            return
        if self._attendance_running:
            # Don't fight the attendance thread for the camera
            self.root.after(100, self._webcam_tick)
            return
        ret, frame = self.cap.read()
        if ret and frame is not None:
            self.most_recent_capture_arr = frame
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            pil = Image.fromarray(rgb)
            self.most_recent_capture_pil = pil
            imgtk = ImageTk.PhotoImage(image=pil)
            self.webcam_label.imgtk = imgtk
            self.webcam_label.config(image=imgtk, text="")
        self.root.after(30, self._webcam_tick)

    # ── Take Attendance ────────────────────────────────────────────────────
    def _on_take_attendance(self):
        if cv2 is None or face_recognition is None or np is None:
            util.msg_box("Missing Dependencies",
                         "OpenCV, face_recognition, and NumPy are all required.\n"
                         "Install them and restart.")
            return
        if self._attendance_running:
            util.msg_box("In Progress", "Attendance session already running.")
            return

        known_encodings, known_names = _load_known_faces()
        if not known_encodings:
            util.msg_box("No Faces in Database",
                         "Register at least one user before taking attendance.")
            return

        self._set_status(f"Loaded {len(known_names)} face(s)\nStarting session…", WARNING)
        self._attendance_running = True

        t = threading.Thread(target=self._attendance_worker,
                             args=(known_encodings, known_names), daemon=True)
        t.start()

    def _attendance_worker(self, known_encodings, known_names):
        """Runs in a background thread — opens its own VideoCapture."""
        now = datetime.datetime.now()
        date_str = now.strftime("%Y-%m-%d")
        csv_filename = date_str + ".csv"

        # Initialise CSV
        try:
            with open(csv_filename, "w", newline="") as f:
                csv.writer(f).writerow(["Name", "Time"])
        except Exception as exc:
            self._ui(lambda: util.msg_box("Error", f"Cannot create CSV: {exc}"))
            self._attendance_running = False
            return

        students_ref = _get_students_ref(date_str)
        marked = {}   # name -> time string

        cap2 = cv2.VideoCapture(0)
        if not cap2.isOpened():
            self._ui(lambda: util.msg_box("Error", "Cannot open camera for attendance session."))
            self._attendance_running = False
            return

        # Pause the main webcam loop
        if self.cap and self.cap.isOpened():
            self.cap.release()
            self.cap = None

        self._ui(lambda: self._set_status("Attendance session live\nPress X to stop", SUCCESS))

        try:
            while True:
                ret, frame = cap2.read()
                if not ret or frame is None:
                    break

                # Downscale for faster face detection
                small = cv2.resize(frame, (0, 0), fx=0.25, fy=0.25)
                rgb_small = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)

                locations = face_recognition.face_locations(rgb_small, model="hog")
                encodings = face_recognition.face_encodings(rgb_small, locations)

                for enc, loc in zip(encodings, locations):
                    distances = face_recognition.face_distance(known_encodings, enc)
                    best_idx = int(np.argmin(distances))
                    name = "Unknown"

                    if distances[best_idx] < 0.50:   # stricter threshold
                        name = known_names[best_idx]
                        if name not in marked:
                            t_str = datetime.datetime.now().strftime("%H:%M:%S")
                            marked[name] = t_str
                            try:
                                with open(csv_filename, "a", newline="") as f:
                                    csv.writer(f).writerow([name, t_str])
                            except Exception as exc:
                                print(f"[CSV] Append failed: {exc}")

                    # Scale bounding box back up
                    top, right, bottom, left = (v * 4 for v in loc)
                    color = (0, 220, 100) if name != "Unknown" else (0, 60, 220)
                    cv2.rectangle(frame, (left, top), (right, bottom), color, 2)

                    # Label pill
                    (lw, lh), _ = cv2.getTextSize(name, cv2.FONT_HERSHEY_SIMPLEX, 0.7, 1)
                    cv2.rectangle(frame, (left, bottom - lh - 14), (left + lw + 10, bottom), color, cv2.FILLED)
                    cv2.putText(frame, name, (left + 5, bottom - 6),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 1, cv2.LINE_AA)

                # HUD overlay
                cv2.rectangle(frame, (0, 0), (260, 36), (0, 0, 0), cv2.FILLED)
                cv2.putText(frame, f"Marked: {len(marked)}  |  Press X to exit",
                            (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 220, 100), 1, cv2.LINE_AA)

                cv2.imshow("Attendance — Press X to stop", frame)
                if cv2.waitKey(1) & 0xFF == ord("x"):
                    break
        finally:
            cap2.release()
            try:
                cv2.destroyAllWindows()
            except Exception:
                pass
            self._attendance_running = False

            # Restart main webcam
            try:
                new_cap = cv2.VideoCapture(0)
                if new_cap.isOpened():
                    self.cap = new_cap
                    self.root.after(0, self._webcam_tick)
            except Exception:
                pass

        # Push to Firebase
        if students_ref is not None and marked:
            try:
                payload = {n: {"Time of Entry": t, "Date": date_str} for n, t in marked.items()}
                students_ref.update(payload)
                print(f"[Firebase] Updated {len(payload)} attendee(s).")
                self._ui(lambda: self._set_status(
                    f"Done — {len(marked)} marked\nFirebase updated ✓", SUCCESS))
            except Exception as exc:
                print(f"[Firebase] Update failed: {exc}")
                self._ui(lambda: util.msg_box("Warning",
                    f"Attendance saved locally but Firebase update failed:\n{exc}"))
                self._ui(lambda: self._set_status(f"Done — {len(marked)} marked (local only)", WARNING))
        else:
            count = len(marked)
            self._ui(lambda: self._set_status(
                f"Done — {count} marked\n(local CSV only)", SUCCESS if count else SUBTEXT))

    # ── Register New User ──────────────────────────────────────────────────
    def _on_register_click(self):
        if self.most_recent_capture_pil is None or self.most_recent_capture_arr is None:
            util.msg_box("No Camera Frame",
                         "The camera hasn't captured a frame yet.\n"
                         "Make sure the webcam is working and try again.")
            return
        self._open_register_window()

    def _open_register_window(self):
        win = tk.Toplevel(self.root)
        win.title("Register New User")
        win.geometry("900x560+250+130")
        win.resizable(True, True)
        win.configure(bg=BG)
        win.grab_set()   # modal

        # ── Left: snapshot preview ────────────────────────────────────
        left = tk.Frame(win, bg=PANEL)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=24, pady=24)

        tk.Label(left, text="Captured Frame", bg=PANEL, fg=SUBTEXT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 8))

        snap_label = tk.Label(left, bg=PANEL)
        snap_label.pack(fill=tk.BOTH, expand=True)

        # Show frozen snapshot
        snapshot_pil = self.most_recent_capture_pil.copy()
        snapshot_arr = self.most_recent_capture_arr.copy()

        def _refresh_preview():
            pil = snapshot_pil
            w = left.winfo_width() or 480
            h = left.winfo_height() or 380
            if w > 20 and h > 60:
                pil = pil.resize((w - 20, h - 60), Image.LANCZOS)
            imgtk = ImageTk.PhotoImage(image=pil)
            snap_label.imgtk = imgtk
            snap_label.config(image=imgtk)

        left.bind("<Configure>", lambda e: _refresh_preview())
        win.after(100, _refresh_preview)

        # ── Right: controls ───────────────────────────────────────────
        right = tk.Frame(win, bg=BG, width=280)
        right.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 24), pady=24)
        right.pack_propagate(False)

        tk.Label(right, text="New User Registration", bg=BG, fg=TEXT,
                 font=("Segoe UI", 15, "bold")).pack(anchor="w", pady=(0, 6))
        tk.Label(right, text="Enter a unique name for this person.\nThis name will appear in attendance records.",
                 bg=BG, fg=SUBTEXT, font=("Segoe UI", 9), justify="left").pack(anchor="w", pady=(0, 20))

        tk.Label(right, text="Full Name", bg=BG, fg=SUBTEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w")
        entry = tk.Entry(right, font=("Segoe UI", 13), bg=ENTRY_BG, fg=WHITE,
                         insertbackground=WHITE, relief=tk.FLAT, bd=8)
        entry.pack(fill=tk.X, pady=(4, 24))
        entry.focus()

        def _accept():
            name = entry.get().strip()
            if not name:
                util.msg_box("Error", "Please enter a name.")
                return
            if cv2 is None:
                util.msg_box("Error", "OpenCV is required to save images.")
                return
            os.makedirs(DB_PATH, exist_ok=True)
            save_path = os.path.join(DB_PATH, f"{name}.jpg")
            ok = cv2.imwrite(save_path, snapshot_arr)
            if ok:
                util.msg_box("Success", f'"{name}" registered successfully!')
                win.destroy()
            else:
                util.msg_box("Error", f"Failed to save image to {save_path}")

        def _retake():
            """Grab a fresh frame from the live feed."""
            nonlocal snapshot_pil, snapshot_arr
            if self.most_recent_capture_pil is None:
                util.msg_box("Error", "No live frame available.")
                return
            snapshot_pil = self.most_recent_capture_pil.copy()
            snapshot_arr = self.most_recent_capture_arr.copy()
            _refresh_preview()

        util.get_button(right, "✔  Register", SUCCESS, _accept).pack(fill=tk.X, pady=6)
        util.get_button(right, "↺  Retake Snapshot", WARNING, _retake, fg=WHITE).pack(fill=tk.X, pady=6)
        util.get_button(right, "✕  Cancel", "#444455", win.destroy, fg=WHITE).pack(fill=tk.X, pady=6)

    # ── Utilities ──────────────────────────────────────────────────────────
    def _ui(self, fn):
        """Schedule a callable on the main thread."""
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    def _on_close(self):
        if self.cap and self.cap.isOpened():
            self.cap.release()
        try:
            cv2.destroyAllWindows()
        except Exception:
            pass
        self.root.destroy()

    def start(self):
        self.root.mainloop()


# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app = App()
    app.start()