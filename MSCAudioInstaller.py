import json
import os
import queue
import re
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
import imageio_ffmpeg


try:
    import pygame

    pygame.mixer.init()
    PYGAME_AVAILABLE = True
except Exception:
    PYGAME_AVAILABLE = False


APP_NAME = "MSCAudio Manager"
APP_VERSION = "2.0"

RADIO_NAME = "Radio"
CD_NAMES = ("CD1", "CD2", "CD3")

RADIO_LIMIT = 199
CD_LIMIT = 15
TOTAL_CD_LIMIT = 45

RADIO_SAMPLE_RATE = 22050
CD_SAMPLE_RATE = 44100

AUDIO_EXTENSIONS = {
    ".mp3",
    ".wav",
    ".flac",
    ".m4a",
    ".ogg",
    ".aac",
}

TRACK_RE = re.compile(
    r"^track(\d+)\.ogg$",
    re.IGNORECASE,
)

STEAM_PATHS = (
    r"Steam\steamapps\common\My Summer Car",
    r"SteamLibrary\steamapps\common\My Summer Car",
    r"Program Files (x86)\Steam\steamapps\common\My Summer Car",
    r"Program Files\Steam\steamapps\common\My Summer Car",
    r"Program Files (x86)\My Summer Car",
    r"Program Files\My Summer Car",
    r"My Summer Car",
    r"Games\My Summer Car",
    r"MSC\My Summer Car",
)


def get_ffmpeg():
    return imageio_ffmpeg.get_ffmpeg_exe()


def get_app_data_dir():
    path = Path(
        os.environ.get(
            "APPDATA",
            Path.home(),
        )
    ) / APP_NAME

    path.mkdir(
        parents=True,
        exist_ok=True,
    )

    return path


def get_manifest_path(game_dir):
    game_id = str(
        Path(game_dir).resolve()
    ).encode(
        "utf-8",
        errors="ignore",
    )

    import hashlib

    digest = hashlib.sha256(
        game_id
    ).hexdigest()[:16]

    return get_app_data_dir() / f"{digest}.json"


class TrackDatabase:
    """
    Stores display names outside the game directory.

    Actual MSC files stay:
        track1.ogg
        track2.ogg
        ...

    The database only remembers:
        Radio/track1.ogg -> Original Song Name
    """

    def __init__(self, game_dir):
        self.game_dir = Path(game_dir)
        self.path = get_manifest_path(
            self.game_dir
        )

        self.data = {
            "game_dir": str(
                self.game_dir.resolve()
            ),
            "tracks": {},
        }

        self.load()

    def load(self):
        if not self.path.exists():
            return

        try:
            with self.path.open(
                "r",
                encoding="utf-8",
            ) as file:
                data = json.load(file)

            if isinstance(data, dict):
                tracks = data.get(
                    "tracks",
                    {},
                )

                if isinstance(tracks, dict):
                    self.data["tracks"] = tracks

        except (
            OSError,
            json.JSONDecodeError,
        ):
            self.data["tracks"] = {}

    def save(self):
        self.data["game_dir"] = str(
            self.game_dir.resolve()
        )

        temp = self.path.with_suffix(
            ".tmp"
        )

        try:
            with temp.open(
                "w",
                encoding="utf-8",
            ) as file:
                json.dump(
                    self.data,
                    file,
                    indent=2,
                    ensure_ascii=False,
                )

            temp.replace(self.path)

        except OSError:
            try:
                if temp.exists():
                    temp.unlink()
            except OSError:
                pass

            raise

    def make_key(self, category, filename):
        return (
            f"{category}/{filename}"
        )

    def get_name(
        self,
        category,
        filename,
    ):
        key = self.make_key(
            category,
            filename,
        )

        value = self.data["tracks"].get(
            key
        )

        if isinstance(value, str) and value.strip():
            return value.strip()

        return Path(filename).stem

    def set_name(
        self,
        category,
        filename,
        name,
    ):
        name = name.strip()

        if not name:
            self.remove_name(
                category,
                filename,
            )
            return

        key = self.make_key(
            category,
            filename,
        )

        self.data["tracks"][key] = name
        self.save()

    def remove_name(
        self,
        category,
        filename,
    ):
        key = self.make_key(
            category,
            filename,
        )

        if key in self.data["tracks"]:
            del self.data["tracks"][key]
            self.save()

    def remove_missing_tracks(self):
        changed = False

        for key in list(
            self.data["tracks"]
        ):
            category, filename = key.split(
                "/",
                1,
            )

            path = (
                self.game_dir
                / category
                / filename
            )

            if not path.exists():
                del self.data["tracks"][key]
                changed = True

        if changed:
            self.save()


def find_game_folder():
    if os.name != "nt":
        return None

    drives = [
        Path(f"{letter}:\\")
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        if Path(
            f"{letter}:\\"
        ).exists()
    ]

    for drive in drives:
        for relative in STEAM_PATHS:
            candidate = drive / relative

            if candidate.is_dir():
                return candidate.resolve()

    return None


def normalize_game_folder(path):
    path = Path(path).expanduser().resolve()

    name = path.name.lower()

    if name == "radio":
        return path.parent

    if name.startswith("cd"):
        return path.parent

    return path


def is_game_folder(path):
    path = Path(path)

    if not path.is_dir():
        return False

    exe = path / "mysummercar.exe"

    if exe.exists():
        return True

    return (
        (path / "My Summer Car_Data").is_dir()
        or (path / "Radio").is_dir()
        or (path / "CD1").is_dir()
        or (path / "CD2").is_dir()
        or (path / "CD3").is_dir()
    )


def get_track_number(path):
    match = TRACK_RE.match(
        path.name
    )

    if not match:
        return None

    return int(
        match.group(1)
    )


def get_tracks(folder, limit=None):
    folder = Path(folder)

    if not folder.is_dir():
        return []

    result = []

    for path in folder.iterdir():
        if not path.is_file():
            continue

        number = get_track_number(path)

        if number is None:
            continue

        if limit is not None:
            if number < 1 or number > limit:
                continue

        result.append(path)

    return sorted(
        result,
        key=lambda path: get_track_number(path),
    )


def get_next_track(folder, limit):
    used = {
        get_track_number(path)
        for path in get_tracks(
            folder,
            limit,
        )
    }

    for number in range(
        1,
        limit + 1,
    ):
        if number not in used:
            return number

    return None


class AudioConverter:
    def __init__(self):
        self.ffmpeg = get_ffmpeg()

    def convert(
        self,
        source,
        destination,
        sample_rate,
    ):
        command = [
            self.ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-vn",
            "-ar",
            str(sample_rate),
            "-ac",
            "2",
            "-c:a",
            "libvorbis",
            "-q:a",
            "4",
            str(destination),
        ]

        kwargs = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }

        if os.name == "nt":
            kwargs["creationflags"] = (
                subprocess.CREATE_NO_WINDOW
            )

        result = subprocess.run(
            command,
            **kwargs,
        )

        if result.returncode != 0:
            error = (
                result.stderr.strip()
                or "FFmpeg conversion failed."
            )

            raise RuntimeError(
                error
            )


class AudioPlayer:
    def __init__(self):
        self.enabled = PYGAME_AVAILABLE

    def stop(self):
        if not self.enabled:
            return

        try:
            pygame.mixer.music.stop()
        except Exception:
            pass

    def play(self, path):
        if not self.enabled:
            raise RuntimeError(
                "Audio playback is unavailable."
            )

        try:
            pygame.mixer.music.load(
                str(path)
            )
            pygame.mixer.music.play()
        except Exception as exc:
            raise RuntimeError(
                f"Could not play {path.name}."
            ) from exc


class TrackManager(ctk.CTkToplevel):

    def __init__(
        self,
        parent,
        game_dir,
    ):
        super().__init__(
            parent
        )

        self.parent = parent
        self.game_dir = Path(game_dir)

        self.db = TrackDatabase(
            self.game_dir
        )

        self.player = AudioPlayer()
        self.category = "Radio"
        self.rows = []

        self.title(
            "MSC Audio Manager"
        )
        self.geometry(
            "700x600"
        )
        self.minsize(
            700,
            600,
        )

        self.configure(
            fg_color="#181818"
        )

        self.protocol(
            "WM_DELETE_WINDOW",
            self.close,
        )

        self.build_ui()
        self.load_category(
            "Radio"
        )

        self.transient(parent)
        self.grab_set()

    def build_ui(self):
        header = ctk.CTkFrame(
            self,
            fg_color="transparent",
        )
        header.pack(
            fill="x",
            padx=18,
            pady=(16, 10),
        )

        ctk.CTkLabel(
            header,
            text="Track Manager",
            font=("Arial", 20, "bold"),
            text_color="#EEEEEE",
        ).pack(
            anchor="w"
        )

        ctk.CTkLabel(
            header,
            text="The names below are display names. "
                 "Game files remain track1.ogg, track2.ogg, etc.",
            font=("Arial", 10),
            text_color="#777777",
        ).pack(
            anchor="w",
            pady=(3, 0),
        )

        self.categories = (
            ctk.CTkSegmentedButton(
                self,
                values=[
                    "Radio",
                    "CD1",
                    "CD2",
                    "CD3",
                ],
                command=self.load_category,
                fg_color="#111111",
                selected_color="#3498DB",
                selected_hover_color="#2980B9",
                unselected_color="#222222",
                unselected_hover_color="#333333",
            )
        )

        self.categories.pack(
            fill="x",
            padx=18,
            pady=(0, 10),
        )

        search_frame = ctk.CTkFrame(
            self,
            fg_color="transparent",
        )
        search_frame.pack(
            fill="x",
            padx=18,
            pady=(0, 8),
        )

        self.search_entry = (
            ctk.CTkEntry(
                search_frame,
                height=32,
                corner_radius=4,
                placeholder_text="Search tracks...",
            )
        )

        self.search_entry.pack(
            side="left",
            fill="x",
            expand=True,
        )

        self.search_entry.bind(
            "<KeyRelease>",
            lambda _: self.refresh_rows(),
        )

        self.list_frame = (
            ctk.CTkScrollableFrame(
                self,
                fg_color="#111111",
                corner_radius=6,
            )
        )

        self.list_frame.pack(
            fill="both",
            expand=True,
            padx=18,
            pady=(0, 10),
        )

        bottom = ctk.CTkFrame(
            self,
            fg_color="transparent",
        )
        bottom.pack(
            fill="x",
            padx=18,
            pady=(0, 16),
        )

        self.count_label = ctk.CTkLabel(
            bottom,
            text="",
            font=("Arial", 10),
            text_color="#777777",
        )

        self.count_label.pack(
            side="left"
        )

        close_button = ctk.CTkButton(
            bottom,
            text="Close",
            width=100,
            height=30,
            corner_radius=4,
            fg_color="#333333",
            hover_color="#555555",
            command=self.close,
        )

        close_button.pack(
            side="right"
        )

    def get_current_tracks(self):
        folder = (
            self.game_dir
            / self.category
        )

        limit = (
            RADIO_LIMIT
            if self.category == "Radio"
            else CD_LIMIT
        )

        return get_tracks(
            folder,
            limit,
        )

    def load_category(self, category):
        self.player.stop()
        self.category = category
        self.refresh_rows()

    def refresh_rows(self):
        for widget in (
            self.list_frame.winfo_children()
        ):
            widget.destroy()

        tracks = self.get_current_tracks()

        search = (
            self.search_entry.get()
            .strip()
            .lower()
        )

        if search:
            tracks = [
                path
                for path in tracks
                if search in path.name.lower()
                or search in self.db.get_name(
                    self.category,
                    path.name,
                ).lower()
            ]

        self.count_label.configure(
            text=(
                f"{len(tracks)} track(s)"
            )
        )

        if not tracks:
            ctk.CTkLabel(
                self.list_frame,
                text="No tracks found.",
                font=("Arial", 11),
                text_color="#777777",
            ).pack(
                pady=50
            )

            return

        for path in tracks:
            self.create_row(
                path
            )

    def create_row(self, path):
        number = get_track_number(
            path
        )

        display_name = (
            self.db.get_name(
                self.category,
                path.name,
            )
        )

        row = ctk.CTkFrame(
            self.list_frame,
            height=58,
            fg_color="#1A1A1A",
            corner_radius=5,
        )

        row.pack(
            fill="x",
            padx=5,
            pady=3,
        )

        row.pack_propagate(
            False
        )

        number_label = ctk.CTkLabel(
            row,
            text=f"{number:02d}",
            width=38,
            font=("Arial", 11, "bold"),
            text_color="#777777",
        )

        number_label.pack(
            side="left",
            padx=(8, 0),
        )

        text_frame = ctk.CTkFrame(
            row,
            fg_color="transparent",
        )

        text_frame.pack(
            side="left",
            fill="both",
            expand=True,
            padx=5,
        )

        name_label = ctk.CTkLabel(
            text_frame,
            text=display_name,
            font=("Arial", 11, "bold"),
            text_color="#EEEEEE",
            anchor="w",
        )

        name_label.pack(
            fill="x",
            pady=(7, 0),
        )

        file_label = ctk.CTkLabel(
            text_frame,
            text=path.name,
            font=("Arial", 9),
            text_color="#666666",
            anchor="w",
        )

        file_label.pack(
            fill="x"
        )

        edit_button = ctk.CTkButton(
            row,
            text="Edit",
            width=52,
            height=27,
            corner_radius=4,
            fg_color="#444444",
            hover_color="#555555",
            command=lambda p=path: self.edit_name(
                p
            ),
        )

        edit_button.pack(
            side="right",
            padx=3,
        )

        delete_button = ctk.CTkButton(
            row,
            text="Delete",
            width=62,
            height=27,
            corner_radius=4,
            fg_color="#8E302A",
            hover_color="#C0392B",
            command=lambda p=path: self.delete_track(
                p
            ),
        )

        delete_button.pack(
            side="right",
            padx=3,
        )

        if self.player.enabled:
            play_button = ctk.CTkButton(
                row,
                text="Play",
                width=52,
                height=27,
                corner_radius=4,
                fg_color="#278A4A",
                hover_color="#2ECC71",
                command=lambda p=path: self.play_track(
                    p
                ),
            )

            play_button.pack(
                side="right",
                padx=3,
            )

    def edit_name(self, path):
        current = self.db.get_name(
            self.category,
            path.name,
        )

        dialog = ctk.CTkInputDialog(
            text="Display name:",
            title=(
                f"Edit track {path.name}"
            ),
        )

        value = dialog.get_input()

        if value is None:
            return

        value = value.strip()

        if not value:
            value = path.stem

        try:
            self.db.set_name(
                self.category,
                path.name,
                value,
            )
        except OSError as exc:
            messagebox.showerror(
                "Save Error",
                str(exc),
                parent=self,
            )
            return

        self.refresh_rows()

    def play_track(self, path):
        try:
            self.player.play(
                path
            )
        except RuntimeError as exc:
            messagebox.showerror(
                "Playback Error",
                str(exc),
                parent=self,
            )

    def delete_track(self, path):
        name = self.db.get_name(
            self.category,
            path.name,
        )

        result = messagebox.askyesno(
            "Delete Track",
            (
                f"Delete this track?\n\n"
                f"{name}\n"
                f"{path.name}"
            ),
            parent=self,
        )

        if not result:
            return

        self.player.stop()

        try:
            path.unlink()

            self.db.remove_name(
                self.category,
                path.name,
            )

        except OSError as exc:
            messagebox.showerror(
                "Delete Error",
                str(exc),
                parent=self,
            )
            return

        self.refresh_rows()

    def close(self):
        self.player.stop()

        try:
            self.grab_release()
        except Exception:
            pass

        self.destroy()


class BackupManager(ctk.CTkToplevel):

    def __init__(
        self,
        parent,
        game_dir,
    ):
        super().__init__(
            parent
        )

        self.parent = parent
        self.game_dir = Path(game_dir)

        self.backup_root = (
            get_app_data_dir()
            / "Backups"
        )

        self.backup_root.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.title(
            "MSC Backup Manager"
        )
        self.geometry(
            "560x450"
        )
        self.configure(
            fg_color="#181818"
        )

        self.protocol(
            "WM_DELETE_WINDOW",
            self.destroy,
        )

        self.build_ui()
        self.load_backups()

        self.transient(parent)
        self.grab_set()

    def build_ui(self):
        ctk.CTkLabel(
            self,
            text="Backup Manager",
            font=("Arial", 20, "bold"),
            text_color="#EEEEEE",
        ).pack(
            anchor="w",
            padx=18,
            pady=(18, 4),
        )

        ctk.CTkLabel(
            self,
            text="Backups contain Radio and CD1-CD3.",
            font=("Arial", 10),
            text_color="#777777",
        ).pack(
            anchor="w",
            padx=18,
            pady=(0, 12),
        )

        self.list_frame = (
            ctk.CTkScrollableFrame(
                self,
                fg_color="#111111",
            )
        )

        self.list_frame.pack(
            fill="both",
            expand=True,
            padx=18,
            pady=(0, 12),
        )

        bottom = ctk.CTkFrame(
            self,
            fg_color="transparent",
        )

        bottom.pack(
            fill="x",
            padx=18,
            pady=(0, 16),
        )

        create_button = ctk.CTkButton(
            bottom,
            text="Create Backup",
            width=120,
            height=32,
            corner_radius=4,
            fg_color="#3498DB",
            hover_color="#2980B9",
            command=self.create_backup,
        )

        create_button.pack(
            side="left"
        )

        ctk.CTkButton(
            bottom,
            text="Close",
            width=90,
            height=32,
            corner_radius=4,
            fg_color="#333333",
            hover_color="#555555",
            command=self.destroy,
        ).pack(
            side="right"
        )

    def load_backups(self):
        for widget in (
            self.list_frame.winfo_children()
        ):
            widget.destroy()

        backups = sorted(
            [
                p
                for p in self.backup_root.iterdir()
                if p.is_dir()
            ],
            reverse=True,
        )

        if not backups:
            ctk.CTkLabel(
                self.list_frame,
                text="No backups created.",
                text_color="#777777",
            ).pack(
                pady=40
            )
            return

        for backup in backups:
            self.create_backup_row(
                backup
            )

    def create_backup_row(self, backup):
        row = ctk.CTkFrame(
            self.list_frame,
            height=48,
            fg_color="#1A1A1A",
            corner_radius=4,
        )

        row.pack(
            fill="x",
            padx=5,
            pady=3,
        )

        row.pack_propagate(
            False
        )

        ctk.CTkLabel(
            row,
            text=backup.name,
            font=("Arial", 11),
            text_color="#EEEEEE",
        ).pack(
            side="left",
            padx=10,
        )

        ctk.CTkButton(
            row,
            text="Restore",
            width=70,
            height=26,
            corner_radius=4,
            fg_color="#278A4A",
            hover_color="#2ECC71",
            command=lambda p=backup: self.restore_backup(
                p
            ),
        ).pack(
            side="right",
            padx=5,
        )

    def create_backup(self):
        timestamp = datetime.now().strftime(
            "%Y-%m-%d_%H-%M-%S"
        )

        destination = (
            self.backup_root
            / timestamp
        )

        try:
            destination.mkdir(
                parents=True
            )

            copied = 0

            for category in (
                RADIO_NAME,
                *CD_NAMES,
            ):
                source = (
                    self.game_dir
                    / category
                )

                if not source.is_dir():
                    continue

                target = (
                    destination
                    / category
                )

                shutil.copytree(
                    source,
                    target,
                )

                copied += len(
                    list(
                        target.iterdir()
                    )
                )

            if copied == 0:
                shutil.rmtree(
                    destination,
                    ignore_errors=True,
                )

                messagebox.showwarning(
                    "Backup",
                    "There are no Radio/CD tracks to back up.",
                    parent=self,
                )
                return

        except OSError as exc:
            shutil.rmtree(
                destination,
                ignore_errors=True,
            )

            messagebox.showerror(
                "Backup Error",
                str(exc),
                parent=self,
            )
            return

        messagebox.showinfo(
            "Backup",
            (
                f"Backup created.\n\n"
                f"{timestamp}\n"
                f"{copied} file(s)"
            ),
            parent=self,
        )

        self.load_backups()

    def restore_backup(self, backup):
        result = messagebox.askyesno(
            "Restore Backup",
            (
                "Restore this backup?\n\n"
                "Existing Radio/CD files with the same "
                "names will be replaced."
            ),
            parent=self,
        )

        if not result:
            return

        try:
            for category in (
                RADIO_NAME,
                *CD_NAMES,
            ):
                source = (
                    backup
                    / category
                )

                if not source.is_dir():
                    continue

                destination = (
                    self.game_dir
                    / category
                )

                destination.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                for file_path in source.iterdir():
                    if not file_path.is_file():
                        continue

                    shutil.copy2(
                        file_path,
                        destination
                        / file_path.name,
                    )

        except OSError as exc:
            messagebox.showerror(
                "Restore Error",
                str(exc),
                parent=self,
            )
            return

        messagebox.showinfo(
            "Restore",
            "Backup restored successfully.",
            parent=self,
        )


class MSCAudioManager(ctk.CTk):

    def __init__(self):
        super().__init__()

        self.converter = AudioConverter()

        self.game_dir = None
        self.files = []

        self.worker = None
        self.ui_queue = queue.Queue()
        self.is_busy = False

        self.title(
            f"{APP_NAME} v{APP_VERSION}"
        )
        self.geometry(
            "720x680"
        )
        self.minsize(
            720,
            680
        )

        self.configure(
            fg_color="#181818"
        )

        self.protocol(
            "WM_DELETE_WINDOW",
            self.close_app,
        )

        self.build_ui()

        self.after(
            150,
            self.auto_detect,
        )

        self.after(
            50,
            self.process_ui_queue,
        )

    def build_ui(self):
        self.build_header()
        self.build_source()
        self.build_destination()
        self.build_target()
        self.build_queue()
        self.build_status()
        self.build_footer()

    def build_header(self):
        frame = ctk.CTkFrame(
            self,
            height=78,
            fg_color="#0F0F0F",
            corner_radius=0,
        )

        frame.pack(
            fill="x"
        )

        ctk.CTkLabel(
            frame,
            text="MSC AUDIO MANAGER",
            font=("Impact", 22, "italic"),
            text_color="#F1C40F",
        ).place(
            relx=0.5,
            rely=0.38,
            anchor="center",
        )

        ctk.CTkLabel(
            frame,
            text=f"Version {APP_VERSION}",
            font=("Arial", 9),
            text_color="#666666",
        ).place(
            relx=0.5,
            rely=0.72,
            anchor="center",
        )

    def build_source(self):
        section = ctk.CTkFrame(
            self,
            fg_color="transparent",
        )

        section.pack(
            fill="x",
            padx=22,
            pady=(14, 5),
        )

        ctk.CTkLabel(
            section,
            text="Audio files",
            font=("Arial", 11, "bold"),
            text_color="#DDDDDD",
        ).pack(
            anchor="w"
        )

        row = ctk.CTkFrame(
            section,
            fg_color="transparent",
        )

        row.pack(
            fill="x",
            pady=(5, 0),
        )

        self.source_entry = ctk.CTkEntry(
            row,
            height=34,
            corner_radius=4,
            placeholder_text="No files selected",
            fg_color="#111111",
            border_color="#444444",
        )

        self.source_entry.pack(
            side="left",
            fill="x",
            expand=True,
            padx=(0, 6),
        )

        self.browse_button = ctk.CTkButton(
            row,
            text="Browse...",
            width=92,
            height=34,
            corner_radius=4,
            fg_color="#333333",
            hover_color="#555555",
            command=self.select_files,
        )

        self.browse_button.pack(
            side="right"
        )

    def build_destination(self):
        section = ctk.CTkFrame(
            self,
            fg_color="transparent",
        )

        section.pack(
            fill="x",
            padx=22,
            pady=5,
        )

        ctk.CTkLabel(
            section,
            text="My Summer Car",
            font=("Arial", 11, "bold"),
            text_color="#DDDDDD",
        ).pack(
            anchor="w"
        )

        row = ctk.CTkFrame(
            section,
            fg_color="transparent",
        )

        row.pack(
            fill="x",
            pady=(5, 0),
        )

        self.game_entry = ctk.CTkEntry(
            row,
            height=34,
            corner_radius=4,
            placeholder_text="Game folder not selected",
            fg_color="#111111",
            border_color="#444444",
        )

        self.game_entry.pack(
            side="left",
            fill="x",
            expand=True,
            padx=(0, 6),
        )

        self.open_button = ctk.CTkButton(
            row,
            text="Open",
            width=62,
            height=34,
            corner_radius=4,
            fg_color="#278A4A",
            hover_color="#2ECC71",
            command=self.open_game_folder,
        )

        self.open_button.pack(
            side="left",
            padx=(0, 6),
        )

        self.game_button = ctk.CTkButton(
            row,
            text="Browse...",
            width=92,
            height=34,
            corner_radius=4,
            fg_color="#333333",
            hover_color="#555555",
            command=self.select_game_folder,
        )

        self.game_button.pack(
            side="right"
        )

    def build_target(self):
        frame = ctk.CTkFrame(
            self,
            fg_color="#121212",
            corner_radius=5,
        )

        frame.pack(
            fill="x",
            padx=22,
            pady=10,
        )

        self.target_var = ctk.StringVar(
            value="CD"
        )

        self.cd_radio = ctk.CTkRadioButton(
            frame,
            text="CD 1 → 2 → 3  |  15 each / 45 total",
            variable=self.target_var,
            value="CD",
            fg_color="#3498DB",
            hover_color="#2980B9",
            command=self.update_capacity,
        )

        self.cd_radio.pack(
            side="left",
            padx=12,
            pady=10,
        )

        self.radio_radio = ctk.CTkRadioButton(
            frame,
            text="Radio  |  199 tracks",
            variable=self.target_var,
            value="Radio",
            fg_color="#3498DB",
            hover_color="#2980B9",
            command=self.update_capacity,
        )

        self.radio_radio.pack(
            side="left",
            padx=12,
            pady=10,
        )

        self.manager_button = ctk.CTkButton(
            frame,
            text="Track Manager",
            width=120,
            height=29,
            corner_radius=4,
            fg_color="#8046A8",
            hover_color="#9B59B6",
            command=self.open_track_manager,
        )

        self.manager_button.pack(
            side="right",
            padx=8,
            pady=8,
        )

        self.backup_button = ctk.CTkButton(
            frame,
            text="Backups",
            width=75,
            height=29,
            corner_radius=4,
            fg_color="#555555",
            hover_color="#666666",
            command=self.open_backup_manager,
        )

        self.backup_button.pack(
            side="right",
            padx=(0, 3),
            pady=8,
        )

    def build_queue(self):
        frame = ctk.CTkFrame(
            self,
            fg_color="#151515",
            border_width=1,
            border_color="#3A3A3A",
            corner_radius=5,
        )

        frame.pack(
            fill="x",
            padx=22,
            pady=(0, 8),
        )

        top = ctk.CTkFrame(
            frame,
            fg_color="transparent",
        )

        top.pack(
            fill="x",
            padx=10,
            pady=(8, 3),
        )

        ctk.CTkLabel(
            top,
            text="Queue",
            font=("Arial", 11, "bold"),
            text_color="#CCCCCC",
        ).pack(
            side="left"
        )

        self.queue_count = ctk.CTkLabel(
            top,
            text="0 files",
            font=("Arial", 10),
            text_color="#777777",
        )

        self.queue_count.pack(
            side="right"
        )

        self.queue_text = ctk.CTkTextbox(
            frame,
            height=90,
            corner_radius=4,
            fg_color="#101010",
            border_width=0,
            text_color="#BBBBBB",
            font=("Consolas", 10),
        )

        self.queue_text.pack(
            fill="x",
            padx=10,
            pady=(0, 10),
        )

        self.queue_text.configure(
            state="disabled"
        )

    def build_status(self):
        frame = ctk.CTkFrame(
            self,
            fg_color="#151515",
            border_width=1,
            border_color="#3A3A3A",
            corner_radius=5,
        )

        frame.pack(
            fill="both",
            expand=True,
            padx=22,
            pady=(0, 8),
        )

        ctk.CTkLabel(
            frame,
            text="Status",
            font=("Arial", 11, "bold"),
            text_color="#CCCCCC",
        ).pack(
            anchor="w",
            padx=12,
            pady=(10, 4),
        )

        self.status_label = ctk.CTkLabel(
            frame,
            text="Searching for My Summer Car...",
            font=("Arial", 11),
            text_color="#999999",
            justify="left",
            anchor="nw",
        )

        self.status_label.pack(
            fill="both",
            expand=True,
            padx=12,
            pady=(0, 5),
        )

        self.progress = ctk.CTkProgressBar(
            frame,
            height=7,
            corner_radius=3,
        )

        self.progress.set(0)

        self.progress.pack(
            fill="x",
            padx=12,
            pady=(0, 12),
        )

        self.convert_button = ctk.CTkButton(
            self,
            text="Convert & Install",
            width=140,
            height=36,
            corner_radius=4,
            fg_color="#3498DB",
            hover_color="#2980B9",
            state="disabled",
            command=self.start_conversion,
        )

        self.convert_button.pack(
            anchor="e",
            padx=22,
            pady=(0, 10),
        )

    def build_footer(self):
        separator = ctk.CTkFrame(
            self,
            height=1,
            fg_color="#333333",
        )

        separator.pack(
            fill="x",
            side="bottom",
        )

        footer = ctk.CTkFrame(
            self,
            height=27,
            fg_color="transparent",
        )

        footer.pack(
            fill="x",
            side="bottom",
        )

        ctk.CTkLabel(
            footer,
            text=(
                f"{APP_NAME} {APP_VERSION}"
            ),
            font=("Arial", 9),
            text_color="#666666",
        ).pack(
            side="left",
            padx=12,
        )

        self.capacity_label = ctk.CTkLabel(
            footer,
            text="",
            font=("Arial", 9),
            text_color="#666666",
        )

        self.capacity_label.pack(
            side="right",
            padx=12,
        )

    def set_status(self, text):
        self.ui_queue.put(
            ("status", text)
        )

    def set_progress(self, value):
        self.ui_queue.put(
            ("progress", value)
        )

    def process_ui_queue(self):
        try:
            while True:
                action, value = (
                    self.ui_queue.get_nowait()
                )

                if action == "status":
                    self.status_label.configure(
                        text=value
                    )

                elif action == "progress":
                    self.progress.set(
                        value
                    )

                elif action == "finished":
                    self.finish_conversion(
                        value
                    )

        except queue.Empty:
            pass

        if self.winfo_exists():
            self.after(
                50,
                self.process_ui_queue,
            )

    def auto_detect(self):
        folder = find_game_folder()

        if folder:
            self.set_game_folder(
                folder
            )
        else:
            self.set_status(
                "My Summer Car was not found automatically.\n"
                "Select the game directory manually."
            )

    def set_game_folder(self, path):
        path = normalize_game_folder(
            path
        )

        if not is_game_folder(path):
            messagebox.showwarning(
                "Invalid folder",
                (
                    "This does not look like a "
                    "My Summer Car installation."
                ),
                parent=self,
            )
            return

        self.game_dir = path

        self.game_entry.delete(
            0,
            "end",
        )

        self.game_entry.insert(
            0,
            str(path),
        )

        self.set_status(
            f"Game folder:\n{path}"
        )

        self.update_capacity()
        self.update_ready()

    def select_game_folder(self):
        if self.is_busy:
            return

        path = filedialog.askdirectory(
            title="Select My Summer Car folder"
        )

        if path:
            self.set_game_folder(
                path
            )

    def select_files(self):
        if self.is_busy:
            return

        files = filedialog.askopenfilenames(
            title="Select audio files",
            filetypes=[
                (
                    "Audio files",
                    "*.mp3 *.wav *.flac *.m4a *.ogg *.aac",
                ),
                (
                    "All files",
                    "*.*",
                ),
            ],
        )

        if not files:
            return

        self.files = [
            Path(path)
            for path in files
            if Path(path).suffix.lower()
            in AUDIO_EXTENSIONS
        ]

        self.source_entry.delete(
            0,
            "end",
        )

        self.source_entry.insert(
            0,
            f"{len(self.files)} file(s) selected",
        )

        self.update_queue()
        self.update_ready()
        self.update_capacity()

    def update_queue(self):
        self.queue_text.configure(
            state="normal"
        )

        self.queue_text.delete(
            "1.0",
            "end",
        )

        for index, path in enumerate(
            self.files,
            start=1,
        ):
            self.queue_text.insert(
                "end",
                f"{index:02d}. {path.stem}\n",
            )

        self.queue_text.configure(
            state="disabled"
        )

        self.queue_count.configure(
            text=(
                f"{len(self.files)} file(s)"
            )
        )

    def get_capacity(self):
        if not self.game_dir:
            return {
                "Radio": (
                    RADIO_LIMIT,
                    0,
                ),
                "CD": (
                    TOTAL_CD_LIMIT,
                    0,
                ),
            }

        radio_folder = (
            self.game_dir
            / RADIO_NAME
        )

        radio_used = len(
            get_tracks(
                radio_folder,
                RADIO_LIMIT,
            )
        )

        cd_used = 0

        for category in CD_NAMES:
            cd_used += len(
                get_tracks(
                    self.game_dir
                    / category,
                    CD_LIMIT,
                )
            )

        return {
            "Radio": (
                RADIO_LIMIT,
                radio_used,
            ),
            "CD": (
                TOTAL_CD_LIMIT,
                cd_used,
            ),
        }

    def update_capacity(self):
        capacity = self.get_capacity()

        radio_total, radio_used = (
            capacity["Radio"]
        )

        cd_total, cd_used = (
            capacity["CD"]
        )

        if self.target_var.get() == "Radio":
            free = (
                radio_total
                - radio_used
            )

            self.capacity_label.configure(
                text=(
                    f"Radio: "
                    f"{radio_used}/{radio_total} "
                    f"used • {free} free"
                )
            )

        else:
            free = (
                cd_total
                - cd_used
            )

            self.capacity_label.configure(
                text=(
                    f"CDs: "
                    f"{cd_used}/{cd_total} "
                    f"used • {free} free"
                )
            )

    def update_ready(self):
        ready = (
            bool(self.files)
            and self.game_dir is not None
            and self.game_dir.is_dir()
            and not self.is_busy
        )

        self.convert_button.configure(
            state=(
                "normal"
                if ready
                else "disabled"
            )
        )

    def open_game_folder(self):
        if not self.game_dir:
            return

        try:
            os.startfile(
                str(self.game_dir)
            )
        except OSError as exc:
            messagebox.showerror(
                "Open Folder",
                str(exc),
                parent=self,
            )

    def open_track_manager(self):
        if self.is_busy:
            return

        if not self.game_dir:
            return

        TrackManager(
            self,
            self.game_dir,
        )

    def open_backup_manager(self):
        if self.is_busy:
            return

        if not self.game_dir:
            return

        BackupManager(
            self,
            self.game_dir,
        )

    def validate_capacity(self):
        count = len(
            self.files
        )

        capacity = self.get_capacity()

        if self.target_var.get() == "Radio":
            total, used = (
                capacity["Radio"]
            )

            free = total - used

            if count > free:
                messagebox.showwarning(
                    "Radio limit",
                    (
                        f"You selected {count} file(s).\n\n"
                        f"Radio has {free} free slot(s).\n"
                        f"Maximum is {RADIO_LIMIT}."
                    ),
                    parent=self,
                )

                return False

            return True

        total, used = (
            capacity["CD"]
        )

        free = total - used

        if count > free:
            messagebox.showwarning(
                "CD limit",
                (
                    f"You selected {count} file(s).\n\n"
                    f"CD1-CD3 have {free} free slot(s).\n"
                    f"Maximum is {TOTAL_CD_LIMIT}."
                ),
                parent=self,
            )

            return False

        return True

    def start_conversion(self):
        if self.is_busy:
            return

        if not self.files:
            return

        if not self.game_dir:
            return

        if not self.validate_capacity():
            return

        self.is_busy = True

        self.progress.set(0)

        self.set_controls(
            False
        )

        mode = self.target_var.get()

        self.worker = threading.Thread(
            target=self.run_conversion,
            args=(mode,),
            daemon=True,
        )

        self.worker.start()

    def run_conversion(self, mode):
        success = 0
        failures = []

        total = len(
            self.files
        )

        try:
            if mode == "Radio":
                success, failures = (
                    self.install_radio(
                        total
                    )
                )

                destination = "Radio"

            else:
                success, failures = (
                    self.install_cds(
                        total
                    )
                )

                destination = (
                    "CD1 → CD2 → CD3"
                )

            self.ui_queue.put(
                (
                    "finished",
                    {
                        "success": success,
                        "total": total,
                        "failures": failures,
                        "destination": destination,
                    },
                )
            )

        except Exception as exc:
            self.ui_queue.put(
                (
                    "finished",
                    {
                        "success": success,
                        "total": total,
                        "failures": failures,
                        "destination": "",
                        "fatal": str(exc),
                    },
                )
            )

    def install_radio(self, total):
        folder = (
            self.game_dir
            / RADIO_NAME
        )

        folder.mkdir(
            parents=True,
            exist_ok=True,
        )

        database = TrackDatabase(
            self.game_dir
        )

        success = 0
        failures = []

        for index, source in enumerate(
            self.files,
            start=1,
        ):
            number = get_next_track(
                folder,
                RADIO_LIMIT,
            )

            if number is None:
                break

            filename = (
                f"track{number}.ogg"
            )

            destination = (
                folder
                / filename
            )

            self.set_status(
                f"[{index}/{total}] "
                f"{source.stem}\n"
                f"→ Radio/{filename}"
            )

            try:
                self.converter.convert(
                    source,
                    destination,
                    RADIO_SAMPLE_RATE,
                )

                database.set_name(
                    RADIO_NAME,
                    filename,
                    source.stem,
                )

                success += 1

            except Exception as exc:
                failures.append(
                    (
                        source.name,
                        str(exc),
                    )
                )

                if destination.exists():
                    try:
                        destination.unlink()
                    except OSError:
                        pass

            self.set_progress(
                index / total
            )

        return success, failures

    def install_cds(self, total):
        database = TrackDatabase(
            self.game_dir
        )

        success = 0
        failures = []

        file_index = 0
        cd_number = 1

        while file_index < total:
            if cd_number > len(
                CD_NAMES
            ):
                break

            category = (
                CD_NAMES[
                    cd_number - 1
                ]
            )

            folder = (
                self.game_dir
                / category
            )

            folder.mkdir(
                parents=True,
                exist_ok=True,
            )

            number = get_next_track(
                folder,
                CD_LIMIT,
            )

            if number is None:
                cd_number += 1
                continue

            source = self.files[
                file_index
            ]

            filename = (
                f"track{number}.ogg"
            )

            destination = (
                folder
                / filename
            )

            self.set_status(
                f"[{file_index + 1}/{total}] "
                f"{source.stem}\n"
                f"→ {category}/{filename}"
            )

            try:
                self.converter.convert(
                    source,
                    destination,
                    CD_SAMPLE_RATE,
                )

                database.set_name(
                    category,
                    filename,
                    source.stem,
                )

                success += 1

            except Exception as exc:
                failures.append(
                    (
                        source.name,
                        str(exc),
                    )
                )

                if destination.exists():
                    try:
                        destination.unlink()
                    except OSError:
                        pass

            file_index += 1

            self.set_progress(
                file_index / total
            )

        return success, failures

    def finish_conversion(self, result):
        self.is_busy = False
        self.worker = None

        fatal = result.get(
            "fatal"
        )

        if fatal:
            self.progress.set(0)

            self.set_status(
                "Conversion failed.\n\n"
                f"{fatal}"
            )

            messagebox.showerror(
                "Conversion Error",
                fatal,
                parent=self,
            )

            self.set_controls(
                True
            )

            return

        success = result[
            "success"
        ]

        total = result[
            "total"
        ]

        failures = result[
            "failures"
        ]

        destination = result[
            "destination"
        ]

        if failures:
            self.set_status(
                f"Finished with errors.\n"
                f"Converted: {success}/{total}\n"
                f"Failed: {len(failures)}\n"
                f"Destination: {destination}"
            )

            details = "\n\n".join(
                f"{name}\n{error}"
                for name, error
                in failures[:10]
            )

            if len(failures) > 10:
                details += (
                    f"\n\n...and "
                    f"{len(failures) - 10} more."
                )

            messagebox.showwarning(
                "Conversion Finished",
                (
                    f"Converted {success} "
                    f"of {total} file(s).\n\n"
                    f"{details}"
                ),
                parent=self,
            )

        else:
            self.progress.set(1)

            self.set_status(
                f"Installation complete.\n"
                f"{success}/{total} file(s) installed.\n"
                f"Destination: {destination}"
            )

            messagebox.showinfo(
                "Installation Complete",
                (
                    f"Successfully installed "
                    f"{success} track(s).\n\n"
                    f"{destination}"
                ),
                parent=self,
            )

        self.update_capacity()

        self.set_controls(
            True
        )

    def set_controls(self, enabled):
        state = (
            "normal"
            if enabled
            else "disabled"
        )

        self.browse_button.configure(
            state=state
        )

        self.game_button.configure(
            state=state
        )

        self.open_button.configure(
            state=state
        )

        self.manager_button.configure(
            state=state
        )

        self.backup_button.configure(
            state=state
        )

        self.cd_radio.configure(
            state=state
        )

        self.radio_radio.configure(
            state=state
        )

        self.update_ready()

    def close_app(self):
        if self.is_busy:
            result = messagebox.askyesno(
                "Conversion in progress",
                (
                    "Conversion is still running.\n\n"
                    "Close the application anyway?"
                ),
                parent=self,
            )

            if not result:
                return

        if PYGAME_AVAILABLE:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass

        self.destroy()


def main():
    try:
        app = MSCAudioManager()
        app.mainloop()

    except Exception as exc:
        try:
            messagebox.showerror(
                APP_NAME,
                str(exc),
            )
        except Exception:
            print(
                f"{APP_NAME}: {exc}"
            )


if __name__ == "__main__":
    main()