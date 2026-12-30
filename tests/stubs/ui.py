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
        self.hidden: bool = False
        self.enabled: bool = True
        self.subviews: list[View] = []
        for key, value in kwargs.items():
            setattr(self, key, value)

    @property
    def width(self) -> float:
        return self.frame[2]

    @property
    def height(self) -> float:
        return self.frame[3]

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return (0, 0, self.width, self.height)

    def add_subview(self, view: View) -> None:
        self.subviews.append(view)

    def remove_subview(self, view: View) -> None:
        if view in self.subviews:
            self.subviews.remove(view)

    def bring_to_front(self) -> None:
        pass

    def present(self, style: str = "default") -> None:
        pass


class Button(View):
    def __init__(self, title: str = "", action=None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.title = title
        self.action = action
        self.tint_color = None
        self.corner_radius = 0
        self.border_width = 0
        self.border_color = None
        self.font = None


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
        self.accessory_type: str = "none"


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


def in_background(fn):
    return fn
