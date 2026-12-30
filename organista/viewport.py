"""Rich Org-mode viewport with formatting, search bar, and persistent word-wrap."""

from __future__ import annotations

import webbrowser
from typing import Callable

import ui  # type: ignore[import-not-found]

from organista.org_format import OrgSearchResult, ViewportPrefsStore, render_org_html
from organista.org_parser import OrgDocument

_EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "tel:", "sms:", "geo:")


def _make_bar_button(title: str, action: object, font_size: int = 12) -> ui.Button:
    btn = ui.Button(title=title, action=action)
    btn.corner_radius = 6
    btn.background_color = "#eef3fc"
    btn.tint_color = "#1a73e8"
    btn.font = ("<system-bold>", font_size)
    return btn


def _set_button_active(btn: ui.Button, active: bool) -> None:
    if active:
        btn.background_color = "#1a73e8"
        btn.tint_color = "#ffffff"
    else:
        btn.background_color = "#eef3fc"
        btn.tint_color = "#1a73e8"


class OrgViewportView(ui.View):
    """WebView-backed Org-mode reader with toolbar, search bar, and word-wrap toggle."""

    def __init__(
        self,
        prefs_store: ViewportPrefsStore | None = None,
        on_close: Callable[[], None] | None = None,
        on_layout_change: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.name = "Org Viewport"
        self.background_color = "#f1f5f9"
        self.frame = (0, 0, 375, 400)

        self.prefs_store = prefs_store or ViewportPrefsStore()
        self.on_close = on_close
        self.on_layout_change = on_layout_change

        self.doc: OrgDocument | None = None
        self.filename: str = ""
        self.word_wrap: bool = self.prefs_store.load_word_wrap(default=True)
        self.search_visible: bool = False
        self.search_query: str = ""
        self.active_match_index: int = 0
        self.match_count: int = 0
        self.filter_headings: bool = False
        self.fold_all: bool = False
        self.user_expanded: bool = False
        self.last_html: str = ""
        self.last_result: OrgSearchResult | None = None

        # Top control bar
        self.search_button = _make_bar_button("🔍 Search", self._on_search_tapped, font_size=11)
        self.wrap_button = _make_bar_button("", self._on_wrap_tapped, font_size=11)
        self.fold_button = _make_bar_button("Fold", self._on_fold_tapped, font_size=11)
        self.expand_button = _make_bar_button("⤢ Full", self._on_expand_tapped, font_size=11)
        self.close_button = _make_bar_button("✕", self._on_close_tapped, font_size=12)
        for btn in (
            self.search_button,
            self.wrap_button,
            self.fold_button,
            self.expand_button,
            self.close_button,
        ):
            self.add_subview(btn)

        # Collapsible search bar
        self.search_field = ui.TextField()
        self.search_field.placeholder = "Search or i.todo t.tag p.a..."
        self.search_field.clear_button_mode = "while_editing"
        self.search_field.autocorrection_type = False
        self.search_field.autocapitalization_type = getattr(ui, "AUTOCAPITALIZE_NONE", 0)
        self.search_field.font = ("<system>", 13)
        self.search_field.text_color = "#111827"
        self.search_field.background_color = "#ffffff"
        self.search_field.border_width = 1
        self.search_field.border_color = "#cbd5e1"
        self.search_field.corner_radius = 6
        self.search_field.delegate = self
        self.search_field.action = self._on_search_action
        self.search_field.hidden = True
        self.add_subview(self.search_field)

        self.match_label = ui.Label()
        self.match_label.font = ("<system>", 11)
        self.match_label.text_color = "#475569"
        self.match_label.alignment = getattr(ui, "ALIGN_CENTER", 1)
        self.match_label.hidden = True
        self.add_subview(self.match_label)

        self.prev_button = _make_bar_button("▲", self._on_prev_tapped, font_size=11)
        self.next_button = _make_bar_button("▼", self._on_next_tapped, font_size=11)
        self.filter_button = _make_bar_button("Filter", self._on_filter_tapped, font_size=11)
        for btn in (self.prev_button, self.next_button, self.filter_button):
            btn.hidden = True
            self.add_subview(btn)

        # Formatted document WebView
        self.webview = ui.WebView()
        self.webview.flex = "WH"
        self.webview.delegate = self
        try:
            self.webview.scales_page_to_fit = False
        except Exception:
            pass
        self.add_subview(self.webview)

        self._sync_button_states()
        self.layout()

    @property
    def is_expanded(self) -> bool:
        """Return True when expanded manually or auto-expanded for search."""
        return self.user_expanded or self.search_visible

    def _sync_button_states(self) -> None:
        self.wrap_button.title = "Wrap: ON" if self.word_wrap else "Wrap: OFF"
        _set_button_active(self.wrap_button, self.word_wrap)
        _set_button_active(self.search_button, self.search_visible)
        self.fold_button.title = "Unfold" if self.fold_all else "Fold"
        self.expand_button.title = "⤡ Split" if self.is_expanded else "⤢ Full"
        self.filter_button.title = "All" if self.filter_headings else "Filter"
        _set_button_active(self.filter_button, self.filter_headings)

    def layout(self) -> None:
        """Lay out the viewport toolbar, optional search bar, and WebView."""
        width = max(self.width, 320)
        height = max(self.height, 140)
        pad = 6
        gap = 4

        top_avail = width - (pad * 2) - (gap * 4)
        close_w = 30
        rem = top_avail - close_w
        search_w = int(rem * 0.29)
        wrap_w = int(rem * 0.30)
        fold_w = int(rem * 0.20)
        expand_w = max(rem - search_w - wrap_w - fold_w, 48)

        x = pad
        self.search_button.frame = (x, 4, search_w, 30)
        x += search_w + gap
        self.wrap_button.frame = (x, 4, wrap_w, 30)
        x += wrap_w + gap
        self.fold_button.frame = (x, 4, fold_w, 30)
        x += fold_w + gap
        self.expand_button.frame = (x, 4, expand_w, 30)
        x += expand_w + gap
        self.close_button.frame = (x, 4, close_w, 30)

        self._sync_button_states()

        if self.search_visible:
            s_avail = width - (pad * 2) - (gap * 4)
            filter_w = 46
            nav_w = 28
            match_w = 48
            field_w = max(s_avail - filter_w - (nav_w * 2) - match_w, 110)

            sx = pad
            self.search_field.hidden = False
            self.search_field.frame = (sx, 40, field_w, 30)
            sx += field_w + gap
            self.match_label.hidden = False
            self.match_label.frame = (sx, 40, match_w, 30)
            sx += match_w + gap
            self.prev_button.hidden = False
            self.prev_button.frame = (sx, 40, nav_w, 30)
            sx += nav_w + gap
            self.next_button.hidden = False
            self.next_button.frame = (sx, 40, nav_w, 30)
            sx += nav_w + gap
            self.filter_button.hidden = False
            self.filter_button.frame = (sx, 40, filter_w, 30)

            web_top = 76
        else:
            self.search_field.hidden = True
            self.match_label.hidden = True
            self.prev_button.hidden = True
            self.next_button.hidden = True
            self.filter_button.hidden = True
            web_top = 38

        self.webview.frame = (0, web_top, width, max(height - web_top, 60))

    def _update_match_label(self, result: OrgSearchResult) -> None:
        if not result.has_query:
            self.match_label.text = ""
        elif result.match_count == 0 and self.filter_headings and result.matched_headings > 0:
            self.match_label.text = f"{result.matched_headings} hdr"
        elif result.match_count == 0:
            self.match_label.text = "0/0"
        else:
            self.match_label.text = f"{result.active_match_index + 1}/{result.match_count}"

    def _render(self) -> OrgSearchResult | None:
        if self.doc is None:
            return None
        result = render_org_html(
            self.doc,
            filename=self.filename,
            word_wrap=self.word_wrap,
            search_query=self.search_query,
            active_match_index=self.active_match_index,
            filter_headings=self.filter_headings,
            fold_all=self.fold_all,
        )
        safe_html = result.html.replace("\x00", "")
        self.last_result = result
        self.last_html = safe_html
        self.match_count = result.match_count
        self.active_match_index = result.active_match_index
        self._update_match_label(result)
        self.webview.load_html(safe_html)
        return result

    def load_document(self, doc: OrgDocument, title: str = "") -> OrgSearchResult | None:
        """Load a parsed OrgDocument into the formatted viewport."""
        self.doc = doc
        self.filename = title
        self.active_match_index = 0
        self.fold_all = False
        self._sync_button_states()
        return self._render()

    def toggle_word_wrap(self) -> bool:
        """Toggle soft word wrap vs horizontal scrolling and persist the preference."""
        self.word_wrap = not self.word_wrap
        self.prefs_store.save_word_wrap(self.word_wrap)
        self._sync_button_states()
        self._render()
        return self.word_wrap

    def toggle_search_bar(self) -> bool:
        """Show or hide the search bar; clearing active filters when closed."""
        self.search_visible = not self.search_visible
        needs_rerender = False
        if not self.search_visible:
            if self.search_field.text or self.search_query or self.filter_headings:
                self.search_field.text = ""
                self.search_query = ""
                self.filter_headings = False
                self.active_match_index = 0
                needs_rerender = True
            if hasattr(self.search_field, "end_editing"):
                self.search_field.end_editing()
        self._sync_button_states()
        self.layout()
        if needs_rerender:
            self._render()
        if self.on_layout_change is not None:
            self.on_layout_change()
        return self.search_visible

    def set_search_query(self, query: str) -> OrgSearchResult | None:
        """Update the active search query and re-render highlighted matches."""
        self.search_query = query
        self.active_match_index = 0
        return self._render()

    def next_match(self) -> int:
        """Advance to the next search match (wrapping around)."""
        if self.match_count <= 0:
            return 0
        self.active_match_index = (self.active_match_index + 1) % self.match_count
        self._render()
        return self.active_match_index

    def prev_match(self) -> int:
        """Jump to the previous search match (wrapping around)."""
        if self.match_count <= 0:
            return 0
        self.active_match_index = (self.active_match_index - 1) % self.match_count
        self._render()
        return self.active_match_index

    def toggle_filter_mode(self) -> bool:
        """Toggle between highlighting in full outline vs filtering to matched headings."""
        self.filter_headings = not self.filter_headings
        self.active_match_index = 0
        self._sync_button_states()
        self._render()
        return self.filter_headings

    def toggle_fold_all(self) -> bool:
        """Toggle folding or unfolding all collapsible outline headings."""
        self.fold_all = not self.fold_all
        self._sync_button_states()
        self._render()
        return self.fold_all

    def toggle_expanded(self) -> bool:
        """Toggle between split view and full-height viewport."""
        self.user_expanded = not self.user_expanded
        self._sync_button_states()
        if self.on_layout_change is not None:
            self.on_layout_change()
        return self.user_expanded

    # --- UI callbacks (executed on UI thread; no blocking I/O) ---

    def _on_search_tapped(self, sender: object) -> None:
        self.toggle_search_bar()

    def _on_wrap_tapped(self, sender: object) -> None:
        self.toggle_word_wrap()

    def _on_fold_tapped(self, sender: object) -> None:
        self.toggle_fold_all()

    def _on_expand_tapped(self, sender: object) -> None:
        self.toggle_expanded()

    def _on_close_tapped(self, sender: object) -> None:
        if self.on_close is not None:
            self.on_close()

    def _on_prev_tapped(self, sender: object) -> None:
        self.prev_match()

    def _on_next_tapped(self, sender: object) -> None:
        self.next_match()

    def _on_filter_tapped(self, sender: object) -> None:
        self.toggle_filter_mode()

    def _on_search_action(self, sender: object) -> None:
        text = getattr(sender, "text", self.search_field.text) or ""
        if text != self.search_query:
            self.set_search_query(text)
        elif self.match_count > 0:
            self.next_match()

    # --- TextField delegate ---

    def textfield_did_change(self, textfield: ui.TextField) -> None:
        self.set_search_query(textfield.text or "")

    def textfield_should_return(self, textfield: ui.TextField) -> bool:
        if hasattr(textfield, "end_editing"):
            textfield.end_editing()
        return True

    # --- WebView delegate ---

    def webview_should_start_load(
        self, webview: ui.WebView, url: str, nav_type: object = None
    ) -> bool:
        if url and url.lower().startswith(_EXTERNAL_SCHEMES):
            webbrowser.open(url)
            return False
        return True
