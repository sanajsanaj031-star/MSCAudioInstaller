import os
import subprocess
import threading
import customtkinter as ctk
from tkinter import filedialog, messagebox

ctk.set_appearance_mode("dark")

class MSCAudioInstaller(ctk.CTk):
    def __init__(self):
        super().__init__()
        
        self.title("MSCAudio installer - My Summer Car")
        self.geometry("600x480")
        self.iconbitmap("Code_Generated_Image.ico")
        self.configure(fg_color="#181818")
        self.resizable(False, False)
        
        self.files = []
        self.output_dir = ""
        
        self.banner = ctk.CTkFrame(self, height=70, fg_color="#0F0F0F", corner_radius=0)
        self.banner.pack(fill="x")
        self.banner_lbl = ctk.CTkLabel(
            self.banner, 
            text="AUDIO CONVERTER FOR MY SUMMER CAR", 
            font=("Impact", 22, "italic"), 
            text_color="#F1C40F"
        )
        self.banner_lbl.place(relx=0.5, rely=0.5, anchor="center")
        
        self.lbl_title = ctk.CTkLabel(
            self, 
            text="Select Game Folder", 
            font=("Courier New", 18), 
            text_color="white"
        )
        self.lbl_title.pack(pady=(15, 10))
        
        self.lbl_src = ctk.CTkLabel(self, text="Select source audio files", font=("Arial", 11), text_color="#DDD")
        self.lbl_src.pack(anchor="w", padx=20)
        
        self.frame_src = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_src.pack(fill="x", padx=20, pady=(0, 10))
        
        self.entry_src = ctk.CTkEntry(self.frame_src, corner_radius=0, border_color="#555", fg_color="#111", text_color="white")
        self.entry_src.pack(side="left", fill="x", expand=True, padx=(0, 5))
        
        self.btn_src = ctk.CTkButton(self.frame_src, text="Change...", width=70, corner_radius=0, fg_color="#333", hover_color="#555", border_width=1, border_color="#555", command=self.select_files)
        self.btn_src.pack(side="right")
        
        self.lbl_dst = ctk.CTkLabel(self, text="Select where game music is saved (Radio or CD)", font=("Arial", 11), text_color="#DDD")
        self.lbl_dst.pack(anchor="w", padx=20)
        
        self.frame_dst = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_dst.pack(fill="x", padx=20, pady=(0, 15))
        
        self.entry_dst = ctk.CTkEntry(self.frame_dst, corner_radius=0, border_color="#555", fg_color="#111", text_color="white")
        self.entry_dst.pack(side="left", fill="x", expand=True, padx=(0, 5))
        
        self.btn_dst = ctk.CTkButton(self.frame_dst, text="Change...", width=70, corner_radius=0, fg_color="#333", hover_color="#555", border_width=1, border_color="#555", command=self.select_folder)
        self.btn_dst.pack(side="right")
        
        self.frame_help = ctk.CTkFrame(self, corner_radius=0, border_width=1, border_color="#555", fg_color="transparent")
        self.frame_help.pack(fill="both", expand=True, padx=20, pady=(10, 10))
        
        self.lbl_help_title = ctk.CTkLabel(self.frame_help, text="Help", font=("Arial", 11, "bold"), text_color="#CCC")
        self.lbl_help_title.pack(anchor="w", padx=10, pady=(5, 0))
        
        help_text = (
            "On this step you need to select your music and the My Summer Car folder.\n"
            "This should happen automatically, if not click \"Change...\"\n\n"
            "If both paths are selected you can go to next step."
        )
        self.lbl_help_text = ctk.CTkLabel(self.frame_help, text=help_text, font=("Arial", 11), text_color="#AAA", justify="left")
        self.lbl_help_text.pack(anchor="nw", padx=10, pady=5)
        
        self.btn_next = ctk.CTkButton(self, text="Next", width=80, corner_radius=0, fg_color="#333", hover_color="#555", border_width=1, border_color="#555", state="disabled", command=self.start_conversion)
        self.btn_next.pack(anchor="e", padx=20, pady=(0, 10))
        
        self.frame_bottom = ctk.CTkFrame(self, fg_color="transparent", height=30)
        self.frame_bottom.pack(fill="x", side="bottom")
        
        self.sep = ctk.CTkFrame(self.frame_bottom, height=1, fg_color="#444")
        self.sep.pack(fill="x", side="top")
        
        self.lbl_version = ctk.CTkLabel(self.frame_bottom, text="MSCAudioInstaller (ver. 1.3.4)", font=("Arial", 10), text_color="#AAA")
        self.lbl_version.pack(side="left", padx=10, pady=2)
        
        self.lbl_about = ctk.CTkLabel(self.frame_bottom, text="About MSCLoader", font=("Arial", 10), text_color="#3498db")
        self.lbl_about.pack(side="right", padx=10, pady=2)

    def select_files(self):
        self.files = filedialog.askopenfilenames(title="Вибери аудіофайли", filetypes=[("Аудіо", "*.mp3 *.wav *.flac *.m4a *.ogg *.aac")])
        if self.files:
            self.entry_src.delete(0, "end")
            self.entry_src.insert(0, f"Selected {len(self.files)} files...")
            self.check_ready()

    def select_folder(self):
        self.output_dir = filedialog.askdirectory(title="Вибери папку гри (Radio або CD)")
        if self.output_dir:
            self.entry_dst.delete(0, "end")
            self.entry_dst.insert(0, self.output_dir)
            self.check_ready()

    def check_ready(self):
        if self.files and self.output_dir:
            self.btn_next.configure(state="normal")
            self.entry_src.configure(text_color="#2ecc71")
            self.entry_dst.configure(text_color="#2ecc71")
            self.lbl_help_text.configure(text="Paths detected! Ready to start conversion.\nClick 'Next' to proceed.")

    def start_conversion(self):
        self.btn_next.configure(state="disabled")
        self.btn_src.configure(state="disabled")
        self.btn_dst.configure(state="disabled")
        
        freq = "22050" if "radio" in self.output_dir.lower() else "44100"
        
        threading.Thread(target=self.process_audio, args=(freq,), daemon=True).start()

    def process_audio(self, freq):
        total = len(self.files)
        success_count = 0
        
        kwargs = {}
        if os.name == 'nt':
            kwargs['creationflags'] = 0x08000000
            
        for i, input_path in enumerate(self.files, 1):
            out_filename = f"track{i}.ogg"
            out_path = os.path.join(self.output_dir, out_filename)
            
            self.lbl_help_text.configure(text=f"Converting: {out_filename} ({i}/{total})\nPlease wait...")
            
            cmd = [
                "ffmpeg", "-y", "-i", input_path, 
                "-vn", "-map_metadata", "-1", 
                "-ac", "1", "-ar", freq, "-c:a", "libvorbis", out_path
            ]
            try:
                subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, **kwargs)
                success_count += 1
            except Exception:
                pass
                
        self.lbl_help_text.configure(text=f"Success! Converted {success_count} out of {total} files.\nYou can close the installer now.")
        messagebox.showinfo("Installation Complete", f"Successfully converted and saved to:\n{self.output_dir}")
        
        self.btn_src.configure(state="normal")
        self.btn_dst.configure(state="normal")

if __name__ == "__main__":
    app = MSCAudioInstaller()
    app.mainloop()