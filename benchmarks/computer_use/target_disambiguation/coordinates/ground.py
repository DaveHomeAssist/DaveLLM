"""Offline hit tests on browser-measured rectangles. Never connect to a desktop."""
import davellm_computer_use as cu
from scripts import benchmark_computer_use as bench


class View:
    """One scroll position of a Windows-style viewport measured in desktop pixels."""

    def __init__(self, display, name):
        state = next(item for item in display["frames"] if item["id"] == name)
        scale = display["scale"]
        self.id = (scale, name)
        self.boxes = dict(state["boxes"])  # Front to back, as painted by the browser.
        monitor = cu.MonitorInfo(0, "Harbor", 0, 0, *display["screen"], round(96 * scale), scale, True)
        region = tuple(display["region"])
        width, height = region[2:]
        # The DOM measurements already include device scale and scrolling. The picture
        # driver enlarges a Windows crop from physical pixels, without scaling it twice.
        shown = cu.closeup_size(width, height, 1.0)
        self.frame = cu.Frame(monitor, width, height, *shown, b"", 0.0, region=region)

    def check(self, source, target, point, space="grid"):
        """Return the outcome, mapped point and frontmost control for a single probe."""
        if source != self.id:
            return "wrong_frame", None, None
        if space not in {"grid", "scaled"}:
            raise ValueError("Expected grid or scaled coordinates")
        frame = self.frame
        try:
            cu.require_on_scale(*point, frame, space)
        except cu.ComputerUseError:
            return "outside", None, None
        left, top, right, bottom = self.boxes[target]
        if (right <= frame.left or bottom <= frame.top or left >= frame.left + frame.physical_width
                or top >= frame.top + frame.physical_height):
            return "offscreen", None, None
        mapped = cu.map_point(*point, frame, space)
        hit = next((key for key, box in self.boxes.items() if bench._inside(mapped, box)), None)
        if hit is None:
            return "off_target", mapped, None
        return ("ok" if hit == target else "wrong_control"), mapped, hit
