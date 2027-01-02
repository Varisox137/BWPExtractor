import argparse
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from bwp_extractor.review import ReviewSession


def format_candidate_details(candidate: dict, match_type: str) -> str:
    if match_type == "multi":
        return (
            f"{candidate['signature']}\n"
            f"missing={candidate['missing_regions']} · matched={candidate['matched_regions']}\n"
            f"region_error={candidate['region_error']} · outside={candidate['outside_ratio']:.2%}"
        )
    return (
        f"{candidate['signature']}\nscore={candidate['score']} · bbox={candidate['bbox']}\n"
        f"position_error={candidate['position_error']} · size_error={candidate['size_error']}"
    )


class ReviewApp:
    _refreshing = False

    def __init__(self, session: ReviewSession):
        self.session = session
        self.root = tk.Tk()
        self.root.title(f"Spine 候选复核 · {session.archive}")
        self.root.geometry("1400x850")
        self.root.minsize(1000, 650)
        self.root.configure(bg="#f7f8fa")
        self.images = []
        self.photo_cache = {}
        self.candidate_buttons = []
        self._thumbnail_after = None
        self.placeholder_image = ImageTk.PhotoImage(Image.new("RGBA", (220, 220)))
        self.preview_window = None
        self.preview_image = None
        self.status = tk.StringVar()
        self.filter_text = tk.StringVar(value="needs_review")
        self.search_text = tk.StringVar()
        self._build()
        shortcuts = (
            ("<Left>", lambda: self.move_atlas(-1)),
            ("<Right>", lambda: self.move_atlas(1)),
            ("<Up>", lambda: self.move_candidate(-1)),
            ("<Down>", lambda: self.move_candidate(1)),
            ("<Return>", self.save),
            ("<Control-s>", self.save_next),
            ("<space>", self.preview),
            ("p", self.play),
            ("f", self.cycle_filter),
        )
        for key, action in shortcuts:
            self.root.bind(key, lambda event, action=action: self._shortcut(event, action))
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    @staticmethod
    def _shortcut(event, action):
        if event.widget.winfo_class() in {"Entry", "TEntry", "TCombobox"}:
            return None
        return action()

    def _build(self) -> None:
        top = ttk.Frame(self.root, padding=12)
        top.pack(fill="x")
        ttk.Label(top, text=self.session.archive, font=("Microsoft YaHei UI", 16, "bold")).pack(side="left")
        play_button = ttk.Button(top, text="播放当前候选 (P)", command=self.play)
        play_button.pack(side="right", padx=(8, 0))
        play_button.bind("<space>", self._preview_from_button)
        ttk.Label(top, text="Ctrl+S 保存并下一组 · Space 首帧 · F 过滤", foreground="#53616f").pack(side="right")
        body = ttk.Frame(self.root, padding=(12, 0, 12, 12))
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body, width=280)
        left.pack(side="left", fill="y", padx=(0, 12))
        left.pack_propagate(False)
        ttk.Label(left, text="Atlas", font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")
        filters = ttk.Combobox(left, textvariable=self.filter_text, state="readonly",
                               values=("needs_review", "saved", "exact", "unsupported", "error", "misc", "all"))
        filters.pack(fill="x", pady=6)
        filters.bind("<<ComboboxSelected>>", lambda _: self.set_filter())
        search = ttk.Entry(left, textvariable=self.search_text)
        search.pack(fill="x", pady=(0, 6))
        self.search_text.trace_add("write", lambda *_: self.set_query())
        self.atlas_list = tk.Listbox(left, activestyle="none", exportselection=False,
                                     bg="white", fg="#17212b", selectbackground="#2a7f7f",
                                     selectforeground="white", font=("Consolas", 10))
        self.atlas_list.pack(fill="both", expand=True)
        self.atlas_list.bind("<<ListboxSelect>>", self.select_atlas)
        self.candidate_canvas = tk.Canvas(body, highlightthickness=0, bg="#f7f8fa")
        self.candidate_scrollbar = ttk.Scrollbar(
            body, orient="vertical", command=self.candidate_canvas.yview,
        )
        self.candidate_canvas.pack(side="left", fill="both", expand=True)
        self.candidate_scrollbar.pack(side="right", fill="y")
        self._connect_candidate_scrollbar()
        self.candidates = ttk.Frame(self.candidate_canvas)
        self.candidate_window = self.candidate_canvas.create_window(
            (0, 0), window=self.candidates, anchor="nw",
        )
        self.candidates.bind("<Configure>", self._update_candidate_scrollregion)
        self.candidate_canvas.bind("<Configure>", self._resize_candidate_window)
        bottom = ttk.Frame(self.root, padding=12)
        bottom.pack(fill="x", side="bottom")
        ttk.Label(bottom, textvariable=self.status, foreground="#53616f").pack(side="left")

    def _connect_candidate_scrollbar(self) -> None:
        self.candidate_canvas.configure(yscrollcommand=self._on_candidate_scroll)

    def _on_candidate_scroll(self, *args) -> None:
        self.candidate_scrollbar.set(*args)
        self._schedule_thumbnail_load()

    def _update_candidate_scrollregion(self, _event=None) -> None:
        self.candidate_canvas.configure(scrollregion=self.candidate_canvas.bbox("all"))
        self._schedule_thumbnail_load()

    def _resize_candidate_window(self, event) -> None:
        self.candidate_canvas.itemconfigure(self.candidate_window, width=event.width)
        self._schedule_thumbnail_load()

    def _schedule_thumbnail_load(self) -> None:
        root = getattr(self, "root", None)
        if root is None or not hasattr(root, "after_idle"):
            return
        if getattr(self, "_thumbnail_after", None) is None:
            self._thumbnail_after = root.after_idle(self._load_visible_thumbnails)

    def _load_candidate_photo(self, signature: str):
        try:
            path = self.session._read_resource(
                f"converted/{self.session.archive}/{signature}.png"
            )
            with Image.open(path) as source:
                source.thumbnail((220, 220))
                image = Image.new("RGBA", (220, 220))
                image.paste(
                    source.convert("RGBA"),
                    ((220 - source.width) // 2, (220 - source.height) // 2),
                    source.convert("RGBA"),
                )
            return ImageTk.PhotoImage(image)
        except (OSError, ValueError):
            return None

    def _load_visible_thumbnails(self) -> None:
        self._thumbnail_after = None
        buttons = getattr(self, "candidate_buttons", [])
        if not buttons:
            return
        height = self.candidate_canvas.winfo_height()
        root = getattr(self, "root", None)
        if height <= 1 or (len(buttons) > 4 and buttons[-1].winfo_y() == 0):
            if root is not None:
                self._thumbnail_after = root.after(25, self._load_visible_thumbnails)
            return
        top = self.candidate_canvas.canvasy(0)
        bottom = top + height
        for index, button in enumerate(buttons):
            signature = self.session.visible_candidates[index]["signature"]
            if signature in self.photo_cache:
                continue
            y = button.winfo_y()
            if y + button.winfo_height() < top - 220 or y > bottom + 220:
                continue
            photo = self._load_candidate_photo(signature)
            if photo is not None:
                self.photo_cache[signature] = photo
                self.images.append(photo)
                if button.winfo_exists():
                    button.configure(image=photo)

    def refresh(self) -> None:
        if self._refreshing:
            return
        view = self.atlas_list.yview()
        self._refreshing = True
        try:
            self._refresh()
        finally:
            self._refreshing = False
            self.atlas_list.yview_moveto(view[0])

    def _refresh(self) -> None:
        self.atlas_list.delete(0, "end")
        for child in self.candidates.winfo_children():
            child.destroy()
        self.images.clear()
        self.candidate_buttons = []
        if not hasattr(self, "photo_cache"):
            self.photo_cache = {}
        placeholder = getattr(self, "placeholder_image", None)
        if placeholder is not None:
            self.images.append(placeholder)
        self.images.extend(self.photo_cache.values())
        items = self.session.filtered_items
        for index, item in enumerate(items):
            marker = "✓" if item["atlas"] in self.session.progress["selections"] else " "
            self.atlas_list.insert("end", f"{marker} {item['atlas']} · {item.get('page', '')}")
        if not items:
            self.status.set("没有匹配当前条件的 atlas")
            return
        self.atlas_list.selection_clear(0, "end")
        self.atlas_list.selection_set(self.session.index)
        current = self.session.current
        ttk.Label(
            self.candidates,
            text=f"page: {current['page']} · skeleton: {current['skeleton']} · status: {current['status']}",
        ).grid(row=0, column=0, columnspan=4, padx=8, pady=(8, 0), sticky="w")
        for index, candidate in enumerate(self.session.visible_candidates):
            signature = candidate["signature"]
            photo = self.photo_cache.get(signature, placeholder)
            details = format_candidate_details(candidate, current["match_type"])
            button = tk.Button(
                self.candidates, text=details,
                image=photo, compound="top", wraplength=220, justify="center",
                font=("Consolas", 9), bg="white", fg="#17212b",
                activebackground="#d9a441", activeforeground="#17212b",
                highlightthickness=2, highlightbackground="#d9a441",
                command=lambda i=index: self.choose_candidate(i),
            )
            button.grid(row=index // 4 + 1, column=index % 4, padx=8, pady=8, sticky="nsew")
            self.candidate_buttons.append(button)
            if index == self.session.candidate_index:
                button.configure(highlightcolor="#d9a441", background="#fff7e6")
        self._schedule_thumbnail_load()
        status = self.session.status
        summary = (
            f"已选 {status['selected']} · 未选 {status['remaining']} · 总计 {status['total']}"
            f" · needs_review {status['needs_review']} · exact {status['exact']}"
            f" · unsupported {status['unsupported']} · error {status['error']} · misc {status.get('misc', 0)}"
        )
        shared = self.session.shared_exact
        if shared:
            summary += " · 共享 exact: " + ", ".join(
                f"{signature}×{len(atlases)}" for signature, atlases in list(shared.items())[:3]
            )
        frequent = [item for item in self.session.frequent_top_candidates if item["count"] > 1]
        if frequent:
            summary += " · 高频 top1: " + ", ".join(
                f"{item['signature']}×{item['count']}" for item in frequent[:3]
            )
        self.status.set(summary + (f" · {current['error']}" if current.get("error") else ""))

    def move_atlas(self, delta: int) -> None:
        self.session.move_atlas(delta)
        self.refresh()

    def move_candidate(self, delta: int) -> None:
        self.session.move_candidate(delta)
        self.refresh()

    def choose_candidate(self, index: int) -> None:
        count = len(self.session.visible_candidates)
        if not count:
            self.status.set("No candidates for current atlas")
            return
        self.session.candidate_index = max(0, min(index, count - 1))
        self.refresh()

    def select_atlas(self, _event=None) -> None:
        if self._refreshing:
            return
        selection = self.atlas_list.curselection()
        if selection:
            self.session.index = selection[0]
            self.session.restore_candidate()
            self.refresh()

    def set_filter(self) -> None:
        self.session.set_filter(self.filter_text.get())
        self.refresh()

    def set_query(self) -> None:
        self.session.query = self.search_text.get()
        self.session.index = self.session.candidate_index = 0
        self.refresh()

    def cycle_filter(self) -> None:
        values = ["needs_review", "saved", "exact", "unsupported", "error", "misc", "all"]
        current = values.index(self.session.filter)
        self.filter_text.set(values[(current + 1) % len(values)])
        self.set_filter()

    def save(self) -> None:
        try:
            self.session.save_selection()
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.set(str(exc))
            return
        self.refresh()

    def save_next(self) -> None:
        try:
            self.session.save_selection()
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.set(str(exc))
            return
        self.session.next_unreviewed()
        self.refresh()

    def play(self) -> None:
        try:
            skel = self.session.play()
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.set(str(exc))
            return
        self.status.set(f"已请求 SpineViewer 加载 · {skel.name}")

    def _preview_from_button(self, _event):
        self.preview()
        return "break"

    def preview(self) -> None:
        try:
            frame = self.session.preview()
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.set(str(exc))
            return
        self._close_preview()
        self.preview_window = tk.Toplevel(self.root)
        self.preview_window.title(f"预览 · {self.session.selected_atlas}")
        self.preview_window.protocol("WM_DELETE_WINDOW", self._close_preview)
        with Image.open(self.session.batch / frame) as source:
            photo = ImageTk.PhotoImage(source)
        self.preview_image = photo
        ttk.Label(self.preview_window, image=photo).pack()

    def _close_preview(self) -> None:
        window = self.preview_window
        self.preview_window = None
        self.preview_image = None
        if window is not None and window.winfo_exists():
            window.destroy()

    def close(self) -> None:
        self._close_preview()
        if getattr(self, "_thumbnail_after", None) is not None:
            self.root.after_cancel(self._thumbnail_after)
            self._thumbnail_after = None
        self.images.clear()
        if hasattr(self, "photo_cache"):
            self.photo_cache.clear()
        self.candidate_buttons = []
        self.placeholder_image = None
        self.root.destroy()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Review Spine atlas image candidates")
    parser.add_argument("batch", type=Path)
    parser.add_argument("--resources", type=Path)
    parser.add_argument("--spine-viewer", type=Path)
    parser.add_argument("--spine-viewer-gui", type=Path)
    parser.add_argument("--no-unpremultiply", action="store_true")
    args = parser.parse_args(argv)
    session = ReviewSession(
        args.batch, args.resources, args.spine_viewer, args.spine_viewer_gui,
        unpremultiply=not args.no_unpremultiply,
    )
    app = ReviewApp(session)
    app.root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
