import argparse
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from bwp_extractor.review import ReviewSession


class ReviewApp:
    def __init__(self, session: ReviewSession):
        self.session = session
        self.root = tk.Tk()
        self.root.title(f"Spine 候选复核 · {session.archive}")
        self.root.geometry("1400x850")
        self.root.minsize(1000, 650)
        self.root.configure(bg="#f7f8fa")
        self.images = []
        self.preview_window = None
        self.status = tk.StringVar()
        self.filter_text = tk.StringVar(value="needs_review")
        self.search_text = tk.StringVar()
        self._build()
        self.root.bind("<Left>", lambda _: self.move_atlas(-1))
        self.root.bind("<Right>", lambda _: self.move_atlas(1))
        self.root.bind("<Up>", lambda _: self.move_candidate(-1))
        self.root.bind("<Down>", lambda _: self.move_candidate(1))
        self.root.bind("<Return>", lambda _: self.save())
        self.root.bind("<Control-s>", lambda _: self.save_next())
        self.root.bind("<space>", lambda _: self.preview())
        self.root.bind("f", lambda _: self.cycle_filter())
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    def _build(self) -> None:
        top = ttk.Frame(self.root, padding=12)
        top.pack(fill="x")
        ttk.Label(top, text=self.session.archive, font=("Microsoft YaHei UI", 16, "bold")).pack(side="left")
        ttk.Label(top, text="Ctrl+S 保存并下一组 · Space 预览 · F 过滤", foreground="#53616f").pack(side="right")
        body = ttk.Frame(self.root, padding=(12, 0, 12, 12))
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body, width=280)
        left.pack(side="left", fill="y", padx=(0, 12))
        left.pack_propagate(False)
        ttk.Label(left, text="Atlas", font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")
        filters = ttk.Combobox(left, textvariable=self.filter_text, state="readonly",
                               values=("needs_review", "exact", "unsupported", "error", "all"))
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
        self.candidates = ttk.Frame(body)
        self.candidates.pack(side="left", fill="both", expand=True)
        bottom = ttk.Frame(self.root, padding=12)
        bottom.pack(fill="x", side="bottom")
        ttk.Label(bottom, textvariable=self.status, foreground="#53616f").pack(side="left")

    def refresh(self) -> None:
        self.atlas_list.delete(0, "end")
        items = self.session.filtered_items
        for index, item in enumerate(items):
            marker = "✓" if item["atlas"] in self.session.progress["selections"] else " "
            self.atlas_list.insert("end", f"{marker} {item['atlas']} · {item.get('page', '')}")
        if not items:
            self.status.set("没有匹配当前条件的 atlas")
            return
        self.atlas_list.selection_set(self.session.index)
        for child in self.candidates.winfo_children():
            child.destroy()
        current = self.session.current
        self.images.clear()
        for index, candidate in enumerate(current["candidates"][:12]):
            signature = candidate["signature"]
            try:
                path = self.session._read_resource(
                    f"converted/{self.session.archive}/{signature}.png"
                )
                with Image.open(path) as source:
                    source.thumbnail((220, 220))
                    photo = ImageTk.PhotoImage(source.copy())
                self.images.append(photo)
            except (OSError, ValueError):
                photo = None
            button = tk.Button(
                self.candidates, text=f"{signature}\nscore={candidate['score']}",
                image=photo, compound="top", wraplength=220, justify="center",
                font=("Consolas", 9), bg="white", fg="#17212b",
                activebackground="#d9a441", activeforeground="#17212b",
                highlightthickness=2, highlightbackground="#d9a441",
                command=lambda i=index: self.choose_candidate(i),
            )
            button.grid(row=index // 4, column=index % 4, padx=8, pady=8, sticky="nsew")
            if index == self.session.candidate_index:
                button.configure(highlightcolor="#d9a441", background="#fff7e6")
        status = self.session.status
        self.status.set(
            f"已选 {status['selected']} · 未选 {status['remaining']} · 总计 {status['total']}"
            + (f" · {current['error']}" if current.get("error") else "")
        )

    def move_atlas(self, delta: int) -> None:
        self.session.move_atlas(delta)
        self.refresh()

    def move_candidate(self, delta: int) -> None:
        self.session.move_candidate(delta)
        self.refresh()

    def choose_candidate(self, index: int) -> None:
        self.session.candidate_index = index
        self.refresh()

    def select_atlas(self, _event=None) -> None:
        selection = self.atlas_list.curselection()
        if selection:
            self.session.index = selection[0]
            self.session.candidate_index = 0
            self.refresh()

    def set_filter(self) -> None:
        self.session.set_filter(self.filter_text.get())
        self.refresh()

    def set_query(self) -> None:
        self.session.query = self.search_text.get()
        self.session.index = self.session.candidate_index = 0
        self.refresh()

    def cycle_filter(self) -> None:
        values = ["needs_review", "exact", "unsupported", "error", "all"]
        current = values.index(self.session.filter)
        self.filter_text.set(values[(current + 1) % len(values)])
        self.set_filter()

    def save(self) -> None:
        self.session.save_selection()
        self.refresh()

    def save_next(self) -> None:
        self.session.save_selection()
        self.session.next_unreviewed()
        self.refresh()

    def preview(self) -> None:
        try:
            frame = self.session.preview()
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.set(str(exc))
            return
        if self.preview_window is not None:
            self.preview_window.destroy()
        self.preview_window = tk.Toplevel(self.root)
        self.preview_window.title(f"预览 · {self.session.selected_atlas}")
        with Image.open(self.session.batch / frame) as source:
            photo = ImageTk.PhotoImage(source)
        self.images.append(photo)
        ttk.Label(self.preview_window, image=photo).pack()

    def close(self) -> None:
        if self.preview_window is not None:
            self.preview_window.destroy()
        self.images.clear()
        self.root.destroy()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Review Spine atlas image candidates")
    parser.add_argument("batch", type=Path)
    parser.add_argument("--resources", type=Path)
    parser.add_argument("--spine-viewer", type=Path)
    args = parser.parse_args(argv)
    session = ReviewSession(args.batch, args.resources, args.spine_viewer)
    app = ReviewApp(session)
    app.root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
