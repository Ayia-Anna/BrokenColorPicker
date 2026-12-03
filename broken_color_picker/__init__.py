from krita import DockWidgetFactory, DockWidgetFactoryBase, Krita

from .docker import BrokenColorPicker


Krita.instance().addDockWidgetFactory(
    DockWidgetFactory("broken_color_picker", DockWidgetFactoryBase.DockRight, BrokenColorPicker)
)
