"""Pure-GDBus StatusNotifierItem + DBusMenu system tray implementation for Linux.

Works natively with KDE Plasma 6, GNOME (AppIndicator extension), XFCE, Waybar, etc.,
inside the GTK4/GLib main loop without needing GTK3 AppIndicator3.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Optional

from gi.repository import Gio, GLib

from aucc.core.config import AppConfig, describe_state

logger = logging.getLogger(__name__)

SNI_OBJECT_PATH = "/StatusNotifierItem"
MENU_OBJECT_PATH = "/MenuBar"

SNI_INTROSPECTION_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="u" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="OverlayIconPixmap" type="a(iiay)" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="AttentionIconPixmap" type="a(iiay)" access="read"/>
    <property name="AttentionMovieName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="Menu" type="o" access="read"/>

    <method name="ContextMenu">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="Activate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="SecondaryActivate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="Scroll">
      <arg name="delta" type="i" direction="in"/>
      <arg name="orientation" type="s" direction="in"/>
    </method>

    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewAttentionIcon"/>
    <signal name="NewOverlayIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus">
      <arg name="status" type="s"/>
    </signal>
  </interface>
</node>
"""

DBUSMENU_INTROSPECTION_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>

    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg name="id" type="i" direction="in"/>
      <arg name="name" type="s" direction="in"/>
      <arg name="value" type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg name="events" type="a(isvu)" direction="in"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="updatesNeeded" type="ai" direction="out"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>

    <signal name="ItemsPropertiesUpdated">
      <arg name="updatedProps" type="a(ia{sv})"/>
      <arg name="removedProps" type="a(ias)"/>
    </signal>
    <signal name="LayoutUpdated">
      <arg name="revision" type="u"/>
      <arg name="parent" type="i"/>
    </signal>
    <signal name="ItemActivationRequested">
      <arg name="id" type="i"/>
      <arg name="timestamp" type="u"/>
    </signal>
  </interface>
</node>
"""

QUICK_COLORS: list[tuple[str, str]] = [
    ("Branco", "#ffffff"),
    ("Vermelho", "#ff0000"),
    ("Verde", "#00ff00"),
    ("Azul", "#0000ff"),
    ("Ciano", "#00ffff"),
    ("Roxo", "#aa00ff"),
    ("Amarelo", "#ffaa00"),
    ("Laranja", "#ff3300"),
]

QUICK_STYLES: list[tuple[str, str]] = [
    ("Arco-íris (Rainbow)", "rainbow"),
    ("Onda (Wave)", "wave"),
    ("Respiração (Breathing)", "breathing"),
    ("Ondulação (Ripple)", "ripple"),
    ("Tecla Reativa", "reactive"),
    ("Aurora", "aurora"),
    ("Fogos de Artifício", "fireworks"),
]


@dataclass
class MenuItemNode:
    """In-memory node representing a DBusMenu item."""

    item_id: int
    label: str = ""
    item_type: str = "standard"
    enabled: bool = True
    toggle_type: Optional[str] = None
    toggle_state: int = -1
    callback: Optional[Callable[[], None]] = None
    children: list["MenuItemNode"] = field(default_factory=list)

    def to_props(self) -> dict[str, GLib.Variant]:
        props: dict[str, GLib.Variant] = {
            "visible": GLib.Variant("b", True),
            "enabled": GLib.Variant("b", self.enabled),
        }
        if self.item_type == "separator":
            props["type"] = GLib.Variant("s", "separator")
            return props

        if self.label:
            props["label"] = GLib.Variant("s", self.label)
        if self.children:
            props["children-display"] = GLib.Variant("s", "submenu")
        if self.toggle_type:
            props["toggle-type"] = GLib.Variant("s", self.toggle_type)
            props["toggle-state"] = GLib.Variant("i", self.toggle_state)
        return props

    def to_tuple(self, depth: int) -> tuple[int, dict[str, GLib.Variant], list[GLib.Variant]]:
        if depth == 0:
            child_variants: list[GLib.Variant] = []
        else:
            next_depth = -1 if depth < 0 else depth - 1
            child_variants = [child.to_variant(next_depth) for child in self.children]
        return (self.item_id, self.to_props(), child_variants)

    def to_variant(self, depth: int) -> GLib.Variant:
        return GLib.Variant("(ia{sv}av)", self.to_tuple(depth))


class StatusNotifierTray:
    """Exports StatusNotifierItem + DBusMenu on the session bus for panel integration."""

    def __init__(
        self,
        on_toggle_window: Callable[[], None],
        on_toggle_power: Callable[[], None],
        on_set_brightness: Callable[[int], None],
        on_step_brightness: Callable[[int], None],
        on_set_color: Callable[[str], None],
        on_set_style: Callable[[str], None],
        on_apply_profile: Callable[[str], None],
        on_quit: Callable[[], None],
        icon_theme_path: str = "",
    ):
        self._on_toggle_window = on_toggle_window
        self._on_toggle_power = on_toggle_power
        self._on_set_brightness = on_set_brightness
        self._on_step_brightness = on_step_brightness
        self._on_set_color = on_set_color
        self._on_set_style = on_set_style
        self._on_apply_profile = on_apply_profile
        self._on_quit = on_quit
        self._icon_theme_path = icon_theme_path

        self._connection: Optional[Gio.DBusConnection] = None
        self._sni_reg_id: int = 0
        self._menu_reg_id: int = 0
        self._watcher_id: int = 0

        self._config = AppConfig()
        self._revision: int = 1
        self._root_node = MenuItemNode(item_id=0)
        self._nodes_by_id: dict[int, MenuItemNode] = {0: self._root_node}
        self._rebuild_menu()

    def start(self, config: AppConfig) -> bool:
        self._config = config
        self._rebuild_menu()
        try:
            self._connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            sni_info = Gio.DBusNodeInfo.new_for_xml(SNI_INTROSPECTION_XML)
            menu_info = Gio.DBusNodeInfo.new_for_xml(DBUSMENU_INTROSPECTION_XML)

            self._sni_reg_id = self._connection.register_object(
                SNI_OBJECT_PATH,
                sni_info.interfaces[0],
                self._on_sni_method_call,
                self._on_sni_get_property,
                None,
            )
            self._menu_reg_id = self._connection.register_object(
                MENU_OBJECT_PATH,
                menu_info.interfaces[0],
                self._on_menu_method_call,
                self._on_menu_get_property,
                None,
            )

            self._watcher_id = Gio.bus_watch_name_on_connection(
                self._connection,
                "org.kde.StatusNotifierWatcher",
                Gio.BusNameWatcherFlags.NONE,
                self._on_watcher_appeared,
                None,
            )
            return True
        except Exception as exc:
            logger.warning("Não foi possível iniciar o ícone na bandeja (SNI): %s", exc)
            return False

    def stop(self) -> None:
        if self._watcher_id:
            Gio.bus_unwatch_name(self._watcher_id)
            self._watcher_id = 0
        if self._connection:
            if self._sni_reg_id:
                self._connection.unregister_object(self._sni_reg_id)
                self._sni_reg_id = 0
            if self._menu_reg_id:
                self._connection.unregister_object(self._menu_reg_id)
                self._menu_reg_id = 0

    def update(self, config: AppConfig) -> None:
        self._config = config
        self._revision += 1
        self._rebuild_menu()
        if not self._connection:
            return
        try:
            self._connection.emit_signal(
                None,
                SNI_OBJECT_PATH,
                "org.kde.StatusNotifierItem",
                "NewToolTip",
                None,
            )
            self._connection.emit_signal(
                None,
                SNI_OBJECT_PATH,
                "org.kde.StatusNotifierItem",
                "NewIcon",
                None,
            )
            self._connection.emit_signal(
                None,
                MENU_OBJECT_PATH,
                "com.canonical.dbusmenu",
                "LayoutUpdated",
                GLib.Variant("(ui)", (self._revision, 0)),
            )
        except Exception as exc:
            logger.debug("Erro ao emitir sinal SNI/DBusMenu: %s", exc)

    def _on_watcher_appeared(self, connection, name, name_owner) -> None:
        unique_name = connection.get_unique_name()
        if not unique_name:
            return
        try:
            connection.call(
                "org.kde.StatusNotifierWatcher",
                "/StatusNotifierWatcher",
                "org.kde.StatusNotifierWatcher",
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", (unique_name,)),
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                None,
                None,
            )
        except Exception as exc:
            logger.warning("Falha ao registrar StatusNotifierItem no watcher: %s", exc)

    def _icon_name(self) -> str:
        return "input-keyboard-symbolic"

    def _tooltip_variant(self) -> GLib.Variant:
        subtitle = describe_state(self._config.current_state)
        return GLib.Variant(
            "(sa(iiay)ss)",
            (
                self._icon_name(),
                [],
                "Avell RGB Control",
                f"{subtitle}\nClique: abrir controle • Scroll: brilho",
            ),
        )

    def _on_sni_get_property(
        self, connection, sender, object_path, interface_name, property_name
    ) -> Optional[GLib.Variant]:
        props = {
            "Category": GLib.Variant("s", "Hardware"),
            "Id": GLib.Variant("s", "aucc-control-center"),
            "Title": GLib.Variant("s", "Avell RGB Control"),
            "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("u", 0),
            "ItemIsMenu": GLib.Variant("b", False),
            "IconName": GLib.Variant("s", self._icon_name()),
            "IconThemePath": GLib.Variant("s", self._icon_theme_path),
            "IconPixmap": GLib.Variant("a(iiay)", []),
            "OverlayIconName": GLib.Variant("s", ""),
            "OverlayIconPixmap": GLib.Variant("a(iiay)", []),
            "AttentionIconName": GLib.Variant("s", ""),
            "AttentionIconPixmap": GLib.Variant("a(iiay)", []),
            "AttentionMovieName": GLib.Variant("s", ""),
            "ToolTip": self._tooltip_variant(),
            "Menu": GLib.Variant("o", MENU_OBJECT_PATH),
        }
        return props.get(property_name)

    def _on_sni_method_call(
        self,
        connection,
        sender,
        object_path,
        interface_name,
        method_name,
        parameters,
        invocation,
    ) -> None:
        if method_name == "Activate":
            GLib.idle_add(self._invoke_safe, self._on_toggle_window)
        elif method_name == "SecondaryActivate":
            GLib.idle_add(self._invoke_safe, self._on_toggle_power)
        elif method_name == "Scroll":
            delta, _orientation = parameters.unpack()
            step = 1 if delta > 0 else -1
            GLib.idle_add(self._invoke_safe, lambda: self._on_step_brightness(step))
        invocation.return_value(None)

    def _rebuild_menu(self) -> None:
        state = self._config.current_state
        next_id = 1
        nodes: dict[int, MenuItemNode] = {}

        def add_node(**kwargs) -> MenuItemNode:
            nonlocal next_id
            node = MenuItemNode(item_id=next_id, **kwargs)
            nodes[next_id] = node
            next_id += 1
            return node

        root = MenuItemNode(item_id=0)
        nodes[0] = root

        # Header status line (disabled label)
        root.children.append(
            add_node(label=describe_state(state), enabled=False)
        )
        root.children.append(add_node(item_type="separator"))

        # Power toggle
        is_on = state.mode != "off"
        root.children.append(
            add_node(
                label="Desligar Teclado" if is_on else "Ligar Teclado",
                callback=self._on_toggle_power,
            )
        )

        # Brightness submenu
        brightness_menu = add_node(label="Brilho")
        brightness_labels = {
            1: "1 — Mínimo",
            2: "2 — Médio",
            3: "3 — Alto",
            4: "4 — Máximo",
        }
        for level in (1, 2, 3, 4):
            brightness_menu.children.append(
                add_node(
                    label=brightness_labels[level],
                    toggle_type="radio",
                    toggle_state=1 if (is_on and state.brightness == level) else 0,
                    callback=lambda lv=level: self._on_set_brightness(lv),
                )
            )
        root.children.append(brightness_menu)

        # Quick colors submenu
        colors_menu = add_node(label="Cores Rápidas")
        for label, hex_code in QUICK_COLORS:
            colors_menu.children.append(
                add_node(
                    label=label,
                    toggle_type="radio",
                    toggle_state=1 if (state.mode == "mono" and state.color == hex_code) else 0,
                    callback=lambda hx=hex_code: self._on_set_color(hx),
                )
            )
        root.children.append(colors_menu)

        # Quick effects submenu
        effects_menu = add_node(label="Efeitos Rápidos")
        for label, style_id in QUICK_STYLES:
            effects_menu.children.append(
                add_node(
                    label=label,
                    toggle_type="radio",
                    toggle_state=1 if (state.mode == "style" and state.style == style_id) else 0,
                    callback=lambda st=style_id: self._on_set_style(st),
                )
            )
        root.children.append(effects_menu)

        # Saved profiles submenu
        if self._config.profiles:
            profiles_menu = add_node(label="Perfis Salvos")
            for profile in self._config.profiles:
                profiles_menu.children.append(
                    add_node(
                        label=profile.name,
                        callback=lambda pname=profile.name: self._on_apply_profile(pname),
                    )
                )
            root.children.append(profiles_menu)

        root.children.append(add_node(item_type="separator"))
        root.children.append(
            add_node(label="Abrir Controle Completo", callback=self._on_toggle_window)
        )
        root.children.append(add_node(label="Sair", callback=self._on_quit))

        self._root_node = root
        self._nodes_by_id = nodes

    def _on_menu_get_property(
        self, connection, sender, object_path, interface_name, property_name
    ) -> Optional[GLib.Variant]:
        props = {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", []),
        }
        return props.get(property_name)

    def _on_menu_method_call(
        self,
        connection,
        sender,
        object_path,
        interface_name,
        method_name,
        parameters,
        invocation,
    ) -> None:
        if method_name == "GetLayout":
            parent_id, recursion_depth, _prop_names = parameters.unpack()
            node = self._nodes_by_id.get(parent_id, self._root_node)
            invocation.return_value(
                GLib.Variant("(u(ia{sv}av))", (self._revision, node.to_tuple(recursion_depth)))
            )
            return

        if method_name == "GetGroupProperties":
            ids, _prop_names = parameters.unpack()
            result = []
            for item_id in ids:
                node = self._nodes_by_id.get(item_id)
                if node is not None:
                    result.append((item_id, node.to_props()))
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (result,)))
            return

        if method_name == "GetProperty":
            item_id, name = parameters.unpack()
            node = self._nodes_by_id.get(item_id)
            value = node.to_props().get(name) if node else None
            if value is None:
                value = GLib.Variant("s", "")
            invocation.return_value(GLib.Variant("(v)", (value,)))
            return

        if method_name == "Event":
            item_id, event_id, _data, _timestamp = parameters.unpack()
            if event_id == "clicked":
                self._trigger_item(item_id)
            invocation.return_value(None)
            return

        if method_name == "EventGroup":
            (events,) = parameters.unpack()
            errors: list[int] = []
            for item_id, event_id, _data, _timestamp in events:
                if item_id not in self._nodes_by_id:
                    errors.append(item_id)
                elif event_id == "clicked":
                    self._trigger_item(item_id)
            invocation.return_value(GLib.Variant("(ai)", (errors,)))
            return

        if method_name == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
            return

        if method_name == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
            return

        invocation.return_value(None)

    def _trigger_item(self, item_id: int) -> None:
        node = self._nodes_by_id.get(item_id)
        if node and node.callback:
            GLib.idle_add(self._invoke_safe, node.callback)

    @staticmethod
    def _invoke_safe(callback: Callable[[], None]) -> bool:
        try:
            callback()
        except Exception as exc:
            logger.exception("Erro ao executar ação da bandeja: %s", exc)
        return False
