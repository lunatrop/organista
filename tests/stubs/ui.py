"""Minimal stub of Pythonista's `ui` module for remote/Linux unit tests."""

from __future__ import annotations


class _LabelProxy:
    def __init__(self) -> None:
        self.text = ""


class View:
    def __init__(self, **kwargs: object) -> None:
        self.name = ""
        self.background_color = None
        self.frame = (0, 0, 100, 100)
        self.flex = ""
        self.subviews: list[View] = []
        for key, value in kwargs.items():
            setattr(self, key, value)

    def add_subview(self, view: View) -> None:
        self.subviews.append(view)

    def present(self, style: str = "default") -> None:
        pass


class SegmentedControl(View):
    def __init__(self, segments=None, selected_index=0, action=None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.segments = segments or []
        self.selected_index = selected_index
        self.action = action


class Label(View):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.text = ""
        self.font = None
        self.text_color = None


class TableViewCell:
    def __init__(self, style: str = "default") -> None:
        self.style = style
        self.text_label = _LabelProxy()
        self.detail_text_label = _LabelProxy()


class TableView(View):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.data_source = None
        self.delegate = None
        self.reloaded = False

    def reload_data(self) -> None:
        self.reloaded = True


class TextView(View):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.text = ""
        self.editable = True
        self.font = None
