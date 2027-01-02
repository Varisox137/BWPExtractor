import json
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest
from PIL import Image

from bwp_extractor.review import ReviewSession

review_script = runpy.run_path("scripts/review_spine.py")
ReviewApp = review_script["ReviewApp"]
format_candidate_details = review_script["format_candidate_details"]


def make_review_batch(tmp_path: Path):
    batch = tmp_path / "batch"
    resources = tmp_path / "resources"
    pairs = []
    for index, atlas in enumerate(("aaaaaaaa", "bbbbbbbb")):
        page = f"page-{atlas}.png"
        pairs.append({
            "archive": "sample.npk", "atlas": atlas, "skeleton": "skel",
            "status": "needs_review" if index == 0 else "exact",
            "selected": "cccccccc", "error": None,
        })
        report_dir = batch / atlas / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "spine-image-match.json").write_text(json.dumps({
            "archive": "sample.npk", "page": page,
            "selected": "cccccccc",
            "candidates": [
                {"signature": "dddddddd", "bbox": [2, 2, 6, 7],
                 "score": 2, "position_error": 1, "size_error": 1},
                {"signature": "cccccccc", "bbox": [2, 2, 6, 6],
                 "score": 4, "position_error": 2, "size_error": 2},
            ],
        }), encoding="utf-8")
        raw = resources / "raw/sample.npk"
        raw.mkdir(parents=True, exist_ok=True)
        (raw / f"{atlas}.atlas").write_text(
            f"\n{page}\nsize: 8,8\nformat: RGBA8888\nfilter: Linear,Linear\n"
            "repeat: none\nregion\n  rotate: false\n  xy: 2, 2\n"
            "  size: 4, 5\n  orig: 4, 5\n  offset: 0, 0\n",
            encoding="utf-8",
        )
        (raw / "skel.binary").write_bytes(b"skeleton")
        converted = resources / "converted/sample.npk"
        converted.mkdir(parents=True, exist_ok=True)
        for signature in ("cccccccc", "dddddddd"):
            Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(converted / f"{signature}.png")
    (batch / "reports").mkdir(exist_ok=True)
    (batch / "reports/summary.json").write_text(json.dumps({
        "archive": "sample.npk", "total_pairs": 2, "eligible": 2,
        "counts": {"exact": 1, "needs_review": 1}, "exact_rate": 0.5,
        "pairs": pairs,
    }), encoding="utf-8")
    (tmp_path / "viewer.exe").write_bytes(b"viewer")
    return batch, resources


def test_review_session_save_resume_and_navigation(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    root_names = batch / "manifest/names.json"
    root_names.parent.mkdir(parents=True)
    root_names.write_bytes(b'{"cccccccc": "algorithm-exact.png"}')
    session = ReviewSession(batch, resources, tmp_path / "viewer.exe")
    session.filter = "needs_review"
    session.candidate_index = 1

    session.save_selection()
    assert session.filtered_items == []
    session.set_filter("all")
    session.next_unreviewed()

    assert root_names.read_bytes() == b'{"cccccccc": "algorithm-exact.png"}'
    atlas_names = json.loads((batch / "aaaaaaaa/manifest/names.json").read_text(encoding="utf-8"))
    assert atlas_names == {"cccccccc": "page-aaaaaaaa.png"}
    assert session.selected_atlas == "bbbbbbbb"
    resumed = ReviewSession(batch, resources)
    assert resumed.filtered_items == []
    resumed.set_filter("saved")
    assert resumed.selected_atlas == "aaaaaaaa"
    assert resumed.selected_candidate == "cccccccc"
    resumed.set_filter("all")
    resumed.move_atlas(1)
    assert resumed.selected_atlas == "bbbbbbbb"
    resumed.move_candidate(-1)
    assert resumed.candidate_index == 0
    resumed.move_candidate(-1)
    assert resumed.candidate_index == 0


def test_review_saved_restores_selected_signature_after_filtering(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    other = tmp_path / "spine-batch-same"
    (other / "reports").mkdir(parents=True)
    (other / "reports/summary.json").write_text(json.dumps({
        "archive": "sample.npk", "pairs": [],
    }), encoding="utf-8")
    (other / "reports/review-progress.json").write_text(json.dumps({
        "archive": "sample.npk",
        "selections": {"eeeeeeee": {"selected": "cccccccc", "selected_index": 0}},
    }), encoding="utf-8")
    session = ReviewSession(batch, resources)
    session.current["candidates"].reverse()

    session.save_selection()
    session.set_filter("saved")

    assert session.progress["selections"]["aaaaaaaa"]["selected_index"] == 0
    assert session.selected_candidate == "dddddddd"


def test_review_needs_review_excludes_only_saved_from_same_archive(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    other = tmp_path / "spine-batch-other"
    (other / "reports").mkdir(parents=True)
    (other / "reports/summary.json").write_text(json.dumps({
        "archive": "other.npk", "pairs": [],
    }), encoding="utf-8")
    (other / "reports/review-progress.json").write_text(json.dumps({
        "archive": "other.npk",
        "selections": {"eeeeeeee": {"selected": "dddddddd", "selected_index": 0}},
    }), encoding="utf-8")
    session = ReviewSession(batch, resources)

    assert [candidate["signature"] for candidate in session.visible_candidates] == [
        "dddddddd", "cccccccc",
    ]

    same = tmp_path / "spine-batch-same"
    (same / "reports").mkdir(parents=True)
    (same / "reports/summary.json").write_text(json.dumps({
        "archive": "sample.npk", "pairs": [],
    }), encoding="utf-8")
    (same / "reports/review-progress.json").write_text(json.dumps({
        "archive": "sample.npk",
        "selections": {"aaaaaaaa": {"selected": "dddddddd", "selected_index": 0}},
    }), encoding="utf-8")
    session = ReviewSession(batch, resources)
    assert session.filtered_items == []
    session.set_filter("all")
    assert [candidate["signature"] for candidate in session.visible_candidates] == [
        "dddddddd", "cccccccc",
    ]


def test_review_needs_review_excludes_saved_from_numeric_batches(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    other = tmp_path / "all-numeric-hero1"
    (other / "reports").mkdir(parents=True)
    (other / "reports/summary.json").write_text(json.dumps({
        "archive": "sample.npk", "pairs": [],
    }), encoding="utf-8")
    (other / "reports/review-progress.json").write_text(json.dumps({
        "archive": "sample.npk",
        "selections": {"aaaaaaaa": {"selected": "dddddddd", "selected_index": 0}},
    }), encoding="utf-8")

    session = ReviewSession(batch, resources)

    assert session.filtered_items == []


def test_review_items_use_natural_page_order(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    summary_path = batch / "reports/summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    pages = {
        "aaaaaaaa": "tree_10.png",
        "bbbbbbbb": "tree_2.png",
        "cccccccc": "alpha.png",
        "dddddddd": "Beta.png",
        "00000000": "tree_2.png",
    }
    for atlas, page in pages.items():
        report_path = batch / atlas / "reports/spine-image-match.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps({
            "archive": "sample.npk", "page": page, "selected": None, "candidates": [],
        }), encoding="utf-8")
        if atlas not in {"aaaaaaaa", "bbbbbbbb"}:
            summary["pairs"].append({
                "atlas": atlas, "status": "needs_review", "selected": None,
                "skeleton": "skel", "error": None,
            })
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    session = ReviewSession(batch, resources)

    session.set_filter("all")

    assert [item["atlas"] for item in session.filtered_items] == [
        "cccccccc", "dddddddd", "00000000", "bbbbbbbb", "aaaaaaaa",
    ]


def test_review_preview_and_shared_statistics(tmp_path: Path, monkeypatch):
    batch, resources = make_review_batch(tmp_path)
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if "query" in command:
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\nborn\t1.1\n")
        if "export" in command:
            target = Path(command[command.index("-o") + 1])
            target.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (10, 10), (255, 0, 0, 255)).save(target)
            return SimpleNamespace(returncode=0)
        raise AssertionError(command)

    monkeypatch.setattr("bwp_extractor.review.subprocess.run", fake_run)
    session = ReviewSession(batch, resources, tmp_path / "viewer.exe")
    session.items[0]["status"] = "exact"
    session.set_filter("all")

    frame = session.preview()

    assert frame == "reports/previews/page-aaaaaaaa.png"
    assert (batch / frame).is_file()
    assert session.shared_exact == {"cccccccc": ["aaaaaaaa", "bbbbbbbb"]}
    assert session.frequent_top_candidates == [{"signature": "dddddddd", "count": 2}]
    assert calls[0][:2] == [str(tmp_path / "viewer.exe"), "query"]
    assert calls[1][calls[1].index("-a") + 1] == "born"


def test_review_preview_requires_resources(tmp_path: Path):
    batch, _ = make_review_batch(tmp_path)
    session = ReviewSession(batch)
    with pytest.raises(ValueError, match="Resources"):
        session.preview()


def test_review_play_launches_gui_with_selected_candidate(tmp_path: Path, monkeypatch):
    batch, resources = make_review_batch(tmp_path)
    cli = tmp_path / "SpineViewerCLI.exe"
    gui = tmp_path / "SpineViewer.exe"
    cli.write_bytes(b"cli")
    gui.write_bytes(b"gui")
    selected = resources / "converted/sample.npk/cccccccc.png"
    selected.write_bytes(b"selected-candidate")
    calls = []

    def fake_popen(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace()

    monkeypatch.setattr("bwp_extractor.review.subprocess.Popen", fake_popen)
    session = ReviewSession(batch, resources, cli, unpremultiply=False)
    session.set_filter("all")
    session.candidate_index = 1

    skel = session.play()

    assert calls[0][0] == [str(gui), str(skel)]
    assert calls[0][1]["cwd"] == gui.parent
    assert calls[0][1]["stdin"] is not None
    assert (skel.parent / "page-aaaaaaaa.png").read_bytes() == b"selected-candidate"
    assert session.progress["selections"] == {}
    assert not (batch / "aaaaaaaa/manifest/names.json").exists()

    other = resources / "converted/sample.npk/dddddddd.png"
    other.write_bytes(b"other-candidate")
    session.candidate_index = 0
    second_skel = session.play()
    assert second_skel == skel
    assert len(calls) == 2
    assert (second_skel.parent / "page-aaaaaaaa.png").read_bytes() == b"other-candidate"


def test_review_play_honors_gui_override(tmp_path: Path, monkeypatch):
    batch, resources = make_review_batch(tmp_path)
    gui = tmp_path / "custom-viewer.exe"
    gui.write_bytes(b"gui")
    calls = []
    monkeypatch.setattr(
        "bwp_extractor.review.subprocess.Popen",
        lambda command, **kwargs: calls.append(command),
    )
    session = ReviewSession(batch, resources, tmp_path / "viewer.exe", gui)

    skel = session.play()

    assert calls == [[str(gui), str(skel)]]


def test_review_play_requires_gui(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    missing = tmp_path / "missing-SpineViewer.exe"
    session = ReviewSession(batch, resources, tmp_path / "viewer.exe", missing)

    with pytest.raises(ValueError, match="SpineViewer GUI"):
        session.play()

    assert "SpineViewer GUI" in session.current["error"]


def test_review_play_without_resources_names_playback(tmp_path: Path):
    batch, _ = make_review_batch(tmp_path)
    session = ReviewSession(batch)

    with pytest.raises(ValueError, match="playback"):
        session.play()


def test_review_app_play_reports_success_and_error():
    app = ReviewApp.__new__(ReviewApp)
    app.session = SimpleNamespace(play=lambda: Path("17709.skel"))
    app.status = TextVariable()

    app.play()

    assert "17709.skel" in app.status.value
    assert "请求" in app.status.value

    def fail():
        raise OSError("launch failed")

    app.session = SimpleNamespace(play=fail)
    app.play()
    assert app.status.value == "launch failed"


def test_review_app_button_space_only_previews():
    app = ReviewApp.__new__(ReviewApp)
    calls = []
    app.preview = lambda: calls.append("preview")
    app.play = lambda: calls.append("play")

    assert app._preview_from_button(None) == "break"
    assert calls == ["preview"]


def test_tkinter_dependencies_available():
    import tkinter
    from PIL import ImageTk

    assert tkinter.TkVersion >= 8.6
    assert ImageTk is not None


def test_missing_atlas_report_is_an_empty_candidate_group(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    summary_path = batch / "reports/summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["pairs"].append({
        "archive": "sample.npk", "atlas": "dddddddd", "skeleton": "skel",
        "status": "unsupported", "selected": None, "error": None,
    })
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    session = ReviewSession(batch, resources)

    session.set_filter("unsupported")

    assert session.current["atlas"] == "dddddddd"
    assert session.current["candidates"] == []


@pytest.mark.parametrize("filter_name", ["exact", "all"])
def test_review_save_rejects_algorithm_exact(tmp_path: Path, filter_name: str):
    batch, resources = make_review_batch(tmp_path)
    root_names = batch / "manifest/names.json"
    root_names.parent.mkdir(parents=True)
    root_names.write_bytes(b'{"cccccccc": "page-bbbbbbbb.png"}')
    session = ReviewSession(batch, resources)
    session.set_filter(filter_name)
    if filter_name == "all":
        session.move_atlas(1)

    with pytest.raises(ValueError, match="exact"):
        session.save_selection()

    assert root_names.read_bytes() == b'{"cccccccc": "page-bbbbbbbb.png"}'
    assert not (batch / "bbbbbbbb/manifest/names.json").exists()
    assert session.progress["selections"] == {}


def test_review_resume_skips_saved_and_restores_next_unreviewed(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    summary_path = batch / "reports/summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["pairs"][0]["status"] = "exact"
    summary["pairs"][1]["status"] = "needs_review"
    extra = {**summary["pairs"][0], "atlas": "dddddddd", "status": "needs_review"}
    summary["pairs"].append(extra)
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    report_dir = batch / "dddddddd/reports"
    report_dir.mkdir(parents=True)
    report = json.loads((batch / "aaaaaaaa/reports/spine-image-match.json").read_text(encoding="utf-8"))
    report["page"] = "page-dddddddd.png"
    (report_dir / "spine-image-match.json").write_text(json.dumps(report), encoding="utf-8")
    session = ReviewSession(batch, resources)
    session.set_filter("all")
    session.move_atlas(1)
    session.candidate_index = 1
    session.save_selection()

    resumed = ReviewSession(batch, resources)

    assert resumed.filter == "needs_review"
    assert resumed.selected_atlas == "dddddddd"
    assert resumed.selected_candidate == "dddddddd"
    assert resumed.candidate_index == 0
    resumed.set_filter("saved")
    assert resumed.selected_atlas == "bbbbbbbb"
    assert resumed.selected_candidate == "cccccccc"
    assert resumed.candidate_index == 1


def test_review_preview_labels_are_stable_across_session_order(tmp_path: Path, monkeypatch):
    batch, resources = make_review_batch(tmp_path)
    for atlas in ("aaaaaaaa", "bbbbbbbb"):
        report_path = batch / atlas / "reports/spine-image-match.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        old_page = report["page"]
        report["page"] = "shared.png"
        report_path.write_text(json.dumps(report), encoding="utf-8")
        atlas_path = resources / f"raw/sample.npk/{atlas}.atlas"
        atlas_path.write_text(atlas_path.read_text(encoding="utf-8").replace(old_page, "shared.png"), encoding="utf-8")

    def fake_run(command, **kwargs):
        if "query" in command:
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\nborn\t1.1\n")
        target = Path(command[command.index("-o") + 1])
        Image.new("RGBA", (10, 10), (255, 0, 0, 255)).save(target)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("bwp_extractor.review.subprocess.run", fake_run)
    first = ReviewSession(batch, resources, tmp_path / "viewer.exe")
    first.set_filter("all")
    first_frames = {first.selected_atlas: first.preview()}
    first.move_atlas(1)
    first_frames[first.selected_atlas] = first.preview()
    second = ReviewSession(batch, resources, tmp_path / "viewer.exe")
    second.set_filter("all")
    second.move_atlas(1)
    second_frames = {second.selected_atlas: second.preview()}
    second.move_atlas(-1)
    second_frames[second.selected_atlas] = second.preview()

    assert first_frames == second_frames == {
        "aaaaaaaa": "reports/previews/shared.png",
        "bbbbbbbb": "reports/previews/shared_bbbbbbbb.png",
    }


def test_review_candidate_selection_navigation_and_save_allow_all_candidates(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    session = ReviewSession(batch, resources)
    session.current["candidates"] = [
        {
            "signature": f"{index:08x}", "bbox": [0, 0, 1, 1], "score": index,
            "position_error": 0, "size_error": 0,
        }
        for index in range(13)
    ]
    session.candidate_index = 12

    assert session.selected_candidate == "0000000c"
    session.move_candidate(1)
    assert session.candidate_index == 12
    session.save_selection()
    names = json.loads((batch / "aaaaaaaa/manifest/names.json").read_text(encoding="utf-8"))
    assert names == {"0000000c": "page-aaaaaaaa.png"}
    assert session.progress["selections"]["aaaaaaaa"]["selected_index"] == 12


def test_review_status_includes_all_categories(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    summary_path = batch / "reports/summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    for atlas, status in (("dddddddd", "unsupported"), ("eeeeeeee", "error")):
        summary["pairs"].append({
            "archive": "sample.npk", "atlas": atlas, "skeleton": "skel",
            "status": status, "selected": None, "error": None,
        })
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    session = ReviewSession(batch, resources)

    assert session.status == {
        "selected": 0,
        "remaining": 4,
        "total": 4,
        "needs_review": 1,
        "exact": 1,
        "unsupported": 1,
        "error": 1,
        "misc": 0,
    }


def test_review_misc_filter_is_separate_from_needs_review(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    session = ReviewSession(batch, resources)
    session.items[0]["status"] = "misc"

    assert session.filtered_items == []
    session.set_filter("misc")
    assert session.selected_atlas == "aaaaaaaa"
    assert session.status["misc"] == 1


class TextVariable:
    def set(self, value):
        self.value = value


def test_review_app_empty_refresh_destroys_stale_candidates():
    child = SimpleNamespace(destroyed=False)
    child.destroy = lambda: setattr(child, "destroyed", True)
    app = ReviewApp.__new__(ReviewApp)
    app.session = SimpleNamespace(filtered_items=[])
    app.atlas_list = SimpleNamespace(delete=lambda *_: None, yview=lambda *args: args if args else (0.0, 1.0), yview_moveto=lambda _fraction: None)
    app.candidates = SimpleNamespace(winfo_children=lambda: [child])
    app.images = [object()]
    app.status = TextVariable()

    app.refresh()

    assert child.destroyed
    assert app.images == []
    assert app.status.value == "没有匹配当前条件的 atlas"


@pytest.mark.parametrize("method_name", ["save", "save_next"])
@pytest.mark.parametrize("message", ["No atlas matches the current filter", "Algorithm exact mappings cannot be manually saved"])
def test_review_app_save_errors_reach_status(method_name: str, message: str):
    class FailingSession:
        next_called = False

        def save_selection(self):
            raise ValueError(message)

        def next_unreviewed(self):
            self.next_called = True

    app = ReviewApp.__new__(ReviewApp)
    app.session = FailingSession()
    app.status = TextVariable()
    refreshed = []
    app.refresh = lambda: refreshed.append(True)

    getattr(app, method_name)()

    assert app.status.value == message
    assert not app.session.next_called
    assert refreshed == []


def test_review_app_shortcuts_ignore_search_inputs():
    for widget_class in ("Entry", "TEntry", "TCombobox"):
        event = SimpleNamespace(widget=SimpleNamespace(winfo_class=lambda: widget_class))
        called = []
        assert ReviewApp._shortcut(event, lambda: called.append(True)) is None
        assert called == []
    event = SimpleNamespace(widget=SimpleNamespace(winfo_class=lambda: "Listbox"))
    called = []
    ReviewApp._shortcut(event, lambda: called.append(True))
    assert called == [True]


def test_review_app_connects_canvas_to_scrollbar():
    app = ReviewApp.__new__(ReviewApp)
    calls = []
    app.candidate_canvas = SimpleNamespace(configure=lambda **kwargs: calls.append(kwargs))
    app.candidate_scrollbar = SimpleNamespace(set=lambda *args: calls.append(args))
    scheduled = []
    app._schedule_thumbnail_load = lambda: scheduled.append(True)

    app._connect_candidate_scrollbar()
    assert calls == [{"yscrollcommand": app._on_candidate_scroll}]

    app._on_candidate_scroll(0.0, 1.0)

    assert calls[1:] == [(0.0, 1.0)]
    assert scheduled == [True]


def test_review_app_choose_candidate_accepts_all_candidates():
    app = ReviewApp.__new__(ReviewApp)
    app.session = SimpleNamespace(
        visible_candidates=[{} for _ in range(13)],
        candidate_index=0,
    )
    app.refresh = lambda: None

    app.choose_candidate(12)

    assert app.session.candidate_index == 12


def test_review_app_preview_close_clears_references_and_ignores_stale_window():
    class Window:
        def __init__(self, exists):
            self.exists = exists
            self.destroy_calls = 0

        def winfo_exists(self):
            return self.exists

        def destroy(self):
            self.destroy_calls += 1
            if not self.exists:
                raise RuntimeError("invalid window")
            self.exists = False

    app = ReviewApp.__new__(ReviewApp)
    window = Window(True)
    app.preview_window = window
    app.preview_image = object()
    app._close_preview()
    assert window.destroy_calls == 1
    assert app.preview_window is None
    assert app.preview_image is None

    stale = Window(False)
    app.preview_window = stale
    app.preview_image = object()
    app.images = []
    root_destroyed = []
    app.root = SimpleNamespace(destroy=lambda: root_destroyed.append(True))
    app.close()
    assert stale.destroy_calls == 0
    assert app.preview_window is None
    assert app.preview_image is None
    assert root_destroyed == [True]


def test_review_app_refresh_shows_design_details_and_hints(monkeypatch):
    class Widget:
        instances = []

        def __init__(self, _parent, **kwargs):
            self.kwargs = kwargs
            self.instances.append(self)

        def grid(self, **_kwargs):
            pass

        def configure(self, **_kwargs):
            pass

    class Button(Widget):
        instances = []

    class Label(Widget):
        instances = []

    monkeypatch.setattr(ReviewApp.refresh.__globals__["tk"], "Button", Button)
    monkeypatch.setattr(ReviewApp.refresh.__globals__["ttk"], "Label", Label)
    candidate = {
        "signature": "dddddddd", "bbox": [2, 2, 6, 7], "score": 2,
        "position_error": 1, "size_error": 1,
    }
    current = {
        "atlas": "aaaaaaaa", "page": "page.png", "skeleton": "skel",
        "status": "needs_review", "candidates": [candidate], "error": None,
        "match_type": "single",
    }

    def missing_image(_relative):
        raise ValueError("no image")

    app = ReviewApp.__new__(ReviewApp)
    app.session = SimpleNamespace(
        archive="sample.npk", filtered_items=[current], current=current,
        visible_candidates=[candidate],
        index=0, candidate_index=0, progress={"selections": {}},
        status={
            "selected": 0, "remaining": 1, "total": 1, "needs_review": 1,
            "exact": 1, "unsupported": 0, "error": 0,
        },
        shared_exact={"cccccccc": ["aaaaaaaa", "bbbbbbbb"]},
        frequent_top_candidates=[{"signature": "dddddddd", "count": 3}],
        _read_resource=missing_image,
    )
    app.atlas_list = SimpleNamespace(
        delete=lambda *_: None, insert=lambda *_: None, selection_set=lambda *_: None,
        selection_clear=lambda *_: None, yview=lambda *args: args if args else (0.0, 1.0),
        yview_moveto=lambda _fraction: None,
    )
    app.candidates = SimpleNamespace(winfo_children=lambda: [])
    app.images = []
    app.status = TextVariable()

    app.refresh()

    header = "\n".join(label.kwargs["text"] for label in Label.instances)
    assert "page.png" in header
    assert "skel" in header
    assert "needs_review" in header
    details = Button.instances[0].kwargs["text"]
    for expected in ("dddddddd", "bbox=[2, 2, 6, 7]", "position_error=1", "size_error=1", "score=2"):
        assert expected in details
    for expected in ("needs_review 1", "exact 1", "unsupported 0", "error 0", "共享 exact", "cccccccc", "高频", "dddddddd"):
        assert expected in app.status.value


def make_multi_review_batch(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    for atlas in ("aaaaaaaa", "bbbbbbbb"):
        single = batch / atlas / "reports/spine-image-match.json"
        report = json.loads(single.read_text(encoding="utf-8"))
        candidates = []
        for index, candidate in enumerate(report["candidates"]):
            candidates.append({
                "signature": candidate["signature"],
                "missing_regions": 0,
                "matched_regions": 7 - index,
                "region_error": 8 + index,
                "outside_alpha": 31 + index,
                "outside_ratio": 0.0001 + index * 0.01,
            })
        report["candidates"] = candidates
        report["exact_candidates"] = []
        report["candidate_errors"] = []
        target = single.with_name("spine-multi-match.json")
        target.write_text(json.dumps(report), encoding="utf-8")
        single.unlink()
    return batch, resources


def test_review_multi_report_defaults_top1_and_saves_only_explicitly(tmp_path: Path):
    batch, resources = make_multi_review_batch(tmp_path)
    session = ReviewSession(batch, resources)
    candidate = session.current["candidates"][0]

    assert session.current["match_type"] == "multi"
    assert session.candidate_index == 0
    assert session.selected_candidate == "dddddddd"
    assert session.progress["selections"] == {}
    details = format_candidate_details(candidate, "multi")
    for expected in ("missing=0", "matched=7", "region_error=8", "outside=0.01%"):
        assert expected in details

    session.save_selection()

    names = json.loads((batch / "aaaaaaaa/manifest/names.json").read_text(encoding="utf-8"))
    assert names == {"dddddddd": "page-aaaaaaaa.png"}
    assert session.progress["selections"]["aaaaaaaa"]["selected"] == "dddddddd"


def test_review_single_candidate_details_remain_compatible():
    candidate = {
        "signature": "dddddddd", "bbox": [2, 2, 6, 7], "score": 2,
        "position_error": 1, "size_error": 1,
    }

    details = format_candidate_details(candidate, "single")

    for expected in ("dddddddd", "score=2", "bbox=[2, 2, 6, 7]", "position_error=1", "size_error=1"):
        assert expected in details


def test_review_single_report_is_preferred_when_both_formats_exist(tmp_path: Path):
    batch, resources = make_multi_review_batch(tmp_path)
    multi = batch / "aaaaaaaa/reports/spine-multi-match.json"
    report = json.loads(multi.read_text(encoding="utf-8"))
    report["page"] = "single.png"
    (batch / "aaaaaaaa/reports/spine-image-match.json").write_text(
        json.dumps(report), encoding="utf-8",
    )

    session = ReviewSession(batch, resources)

    assert session.current["match_type"] == "single"
    assert session.current["page"] == "single.png"


def test_review_multi_selection_resumes_after_restart(tmp_path: Path):
    batch, resources = make_multi_review_batch(tmp_path)
    session = ReviewSession(batch, resources)
    session.save_selection()

    resumed = ReviewSession(batch, resources)

    assert resumed.filtered_items == []
    resumed.set_filter("saved")
    assert resumed.selected_atlas == "aaaaaaaa"
    assert resumed.selected_candidate == "dddddddd"
    assert resumed.current["match_type"] == "multi"


def test_review_saved_filter_excludes_confirmed_and_resumes_unreviewed(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    summary_path = batch / "reports/summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["pairs"][1]["status"] = "needs_review"
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    session = ReviewSession(batch, resources)
    session.candidate_index = 1
    session.save_selection()

    assert [item["atlas"] for item in session.filtered_items] == ["bbbbbbbb"]
    assert session.selected_atlas == "bbbbbbbb"
    assert session.candidate_index == 0
    session.set_filter("saved")
    assert [item["atlas"] for item in session.filtered_items] == ["aaaaaaaa"]
    assert session.selected_candidate == "cccccccc"
    assert session.candidate_index == 1

    resumed = ReviewSession(batch, resources)
    assert resumed.selected_atlas == "bbbbbbbb"
    assert resumed.candidate_index == 0
    resumed.save_selection()
    resumed.set_filter("saved")
    assert [item["atlas"] for item in resumed.filtered_items] == ["aaaaaaaa", "bbbbbbbb"]
    resumed.set_filter("needs_review")
    assert resumed.filtered_items == []
    resumed.move_candidate(1)
    resumed.move_candidate(-1)
    assert resumed.candidate_index == 0


def test_review_app_cycle_filter_includes_saved():
    app = ReviewApp.__new__(ReviewApp)
    app.session = SimpleNamespace(filter="needs_review")
    app.filter_text = TextVariable()
    app.set_filter = lambda: None

    app.cycle_filter()
    assert app.filter_text.value == "saved"
    app.session.filter = "saved"
    app.cycle_filter()
    assert app.filter_text.value == "exact"


def test_review_app_select_atlas_restores_saved_candidate():
    app = ReviewApp.__new__(ReviewApp)
    app.atlas_list = SimpleNamespace(curselection=lambda: (0,))
    app.refresh = lambda: None

    def restore():
        app.session.candidate_index = 1

    app.session = SimpleNamespace(index=0, candidate_index=0, restore_candidate=restore)

    app.select_atlas()

    assert app.session.index == 0
    assert app.session.candidate_index == 1


def test_review_preview_unpremultiplies_pma_candidate_and_can_disable(tmp_path: Path, monkeypatch):
    batch, resources = make_review_batch(tmp_path)
    candidate = resources / "converted/sample.npk/dddddddd.png"
    pma = Image.new("RGBA", (8, 8))
    pixels = []
    for index in range(64):
        alpha = 32 + (index % 16) * 8
        base = (255, 200, 100) if index < 8 else (200, 100, 50)
        pixels.append((*[round(channel * alpha / 255) for channel in base], alpha))
    pma.putdata(pixels)
    pma.save(candidate)
    source_pixel = pma.getpixel((0, 0))

    def fake_run(command, **kwargs):
        if "query" in command:
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\nborn\t1.1\n")
        target = Path(command[command.index("-o") + 1])
        Image.new("RGBA", (10, 10), (255, 0, 0, 255)).save(target)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("bwp_extractor.review.subprocess.run", fake_run)
    viewer = tmp_path / "viewer.exe"
    session = ReviewSession(batch, resources, viewer)

    session.preview()

    bundled = batch / "curated/spine/page-aaaaaaaa/page-aaaaaaaa.png"
    with Image.open(bundled) as image:
        assert image.convert("RGBA").getpixel((0, 0))[0] == 255

    disabled = ReviewSession(batch, resources, viewer, unpremultiply=False)
    disabled.preview()
    with Image.open(bundled) as image:
        assert image.convert("RGBA").getpixel((0, 0)) == source_pixel


def test_review_app_refresh_preserves_scroll_and_does_not_reselect_atlas(monkeypatch):
    class Widget:
        def __init__(self, _parent, **kwargs):
            self.kwargs = kwargs

        def grid(self, **_kwargs):
            pass

        def configure(self, **_kwargs):
            pass

    class Listbox:
        def __init__(self, app):
            self.app = app
            self.view = (0.65, 0.95)

        def delete(self, *_args):
            self.view = (0.0, 1.0)

        def insert(self, *_args):
            pass

        def selection_set(self, index):
            self.app.select_atlas()

        def curselection(self):
            return (2,)

        def selection_clear(self, *_args):
            pass

        def yview_moveto(self, fraction):
            self.view = (fraction, min(1.0, fraction + 0.3))

        def yview(self, *args):
            if args:
                self.view = args
            return self.view

    monkeypatch.setattr(ReviewApp.refresh.__globals__["tk"], "Button", Widget)
    monkeypatch.setattr(ReviewApp.refresh.__globals__["ttk"], "Label", Widget)
    candidate = {
        "signature": "dddddddd", "bbox": [2, 2, 6, 7], "score": 2,
        "position_error": 1, "size_error": 1,
    }
    current = {
        "atlas": "cccccccc", "page": "page.png", "skeleton": "skel",
        "status": "needs_review", "candidates": [candidate], "error": None,
        "match_type": "single",
    }
    app = ReviewApp.__new__(ReviewApp)
    app.session = SimpleNamespace(
        archive="sample.npk",
        filtered_items=[current, current, current],
        current=current,
        visible_candidates=[candidate],
        index=2,
        candidate_index=1,
        progress={"selections": {}},
        status={
            "selected": 0, "remaining": 3, "total": 3, "needs_review": 3,
            "exact": 0, "unsupported": 0, "error": 0,
        },
        shared_exact={},
        frequent_top_candidates=[],
        restore_candidate=lambda: setattr(app.session, "candidate_index", 0),
        _read_resource=lambda _relative: (_ for _ in ()).throw(ValueError("no image")),
    )
    app.atlas_list = Listbox(app)
    app.candidates = SimpleNamespace(winfo_children=lambda: [])
    app.images = []
    app.status = TextVariable()

    app.refresh()

    assert app.atlas_list.view == (0.65, 0.95)
    assert app.session.index == 2
    assert app.session.candidate_index == 1


def test_review_app_refresh_defers_candidate_image_loading(monkeypatch):
    class Widget:
        def __init__(self, _parent, **kwargs):
            self.kwargs = kwargs

        def grid(self, **_kwargs):
            pass

        def configure(self, **_kwargs):
            pass

    monkeypatch.setattr(ReviewApp.refresh.__globals__["tk"], "Button", Widget)
    monkeypatch.setattr(ReviewApp.refresh.__globals__["ttk"], "Label", Widget)
    candidates = [{
        "signature": f"{index:08x}", "bbox": [0, 0, 1, 1], "score": index,
        "position_error": 0, "size_error": 0,
    } for index in range(100)]
    current = {
        "atlas": "aaaaaaaa", "page": "page.png", "skeleton": "skel",
        "status": "needs_review", "candidates": candidates, "error": None,
        "match_type": "single",
    }
    reads = []
    app = ReviewApp.__new__(ReviewApp)
    app.session = SimpleNamespace(
        archive="sample.npk", filtered_items=[current], current=current,
        visible_candidates=candidates, index=0, candidate_index=0,
        progress={"selections": {}},
        status={"selected": 0, "remaining": 1, "total": 1, "needs_review": 1,
                "exact": 0, "unsupported": 0, "error": 0},
        shared_exact={}, frequent_top_candidates=[],
        _read_resource=lambda relative: reads.append(relative) or "missing.png",
    )
    app.atlas_list = SimpleNamespace(
        delete=lambda *_: None, insert=lambda *_: None, selection_set=lambda *_: None,
        selection_clear=lambda *_: None, yview=lambda *args: args if args else (0.0, 1.0),
        yview_moveto=lambda _fraction: None,
    )
    app.candidates = SimpleNamespace(winfo_children=lambda: [])
    app.images = []
    app.status = TextVariable()

    app.refresh()

    assert reads == []


def test_review_app_loads_only_visible_candidate_thumbnails():
    class Button:
        def __init__(self, y):
            self.y = y
            self.image = None

        def winfo_y(self):
            return self.y

        def winfo_height(self):
            return 300

        def winfo_exists(self):
            return True

        def configure(self, **kwargs):
            self.image = kwargs.get("image", self.image)

    app = ReviewApp.__new__(ReviewApp)
    buttons = [Button(0), Button(1000), Button(2000)]
    app.candidate_buttons = buttons
    app.candidate_canvas = SimpleNamespace(
        canvasy=lambda _value: 1000,
        winfo_height=lambda: 300,
    )
    app.session = SimpleNamespace(visible_candidates=[
        {"signature": "aaaaaaaa"}, {"signature": "bbbbbbbb"}, {"signature": "cccccccc"},
    ])
    app.photo_cache = {}
    app.images = []
    app._thumbnail_after = "pending"
    photo = object()
    loads = []
    app._load_candidate_photo = lambda signature: loads.append(signature) or photo

    app._load_visible_thumbnails()

    assert loads == ["bbbbbbbb"]
    assert app.photo_cache == {"bbbbbbbb": photo}
    assert buttons[1].image is photo
    assert app._thumbnail_after is None


def test_review_app_waits_for_candidate_layout_before_loading():
    class Button:
        def winfo_y(self):
            return 0

        def winfo_height(self):
            return 0

    app = ReviewApp.__new__(ReviewApp)
    app.candidate_buttons = [Button() for _ in range(8)]
    app.candidate_canvas = SimpleNamespace(
        canvasy=lambda _value: 0,
        winfo_height=lambda: 1,
    )
    app.session = SimpleNamespace(visible_candidates=[
        {"signature": f"{index:08x}"} for index in range(8)
    ])
    app.photo_cache = {}
    app.images = []
    app._thumbnail_after = "pending"
    callbacks = []
    app.root = SimpleNamespace(after=lambda _delay, callback: callbacks.append(callback) or "next")
    loads = []
    app._load_candidate_photo = lambda signature: loads.append(signature)

    app._load_visible_thumbnails()

    assert loads == []
    assert callbacks == [app._load_visible_thumbnails]
    assert app._thumbnail_after == "next"
