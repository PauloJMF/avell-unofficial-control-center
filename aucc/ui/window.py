"""GTK4 + Libadwaita main control window for Avell RGB Control Center."""

from __future__ import annotations

from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from aucc.core.colors import list_named_colors
from aucc.core.config import AppConfig, KeyboardState, describe_state
from aucc.core.controller import STYLE_COLOR_OPTIONS, STYLE_METADATA

SWATCH_CSS = """
.aucc-swatch {
    min-width: 28px;
    min-height: 28px;
    padding: 0;
    border-radius: 999px;
    border: 2px solid alpha(@window_fg_color, 0.22);
    transition: transform 120ms ease, border-color 120ms ease;
}
.aucc-swatch:hover {
    border-color: @accent_color;
}
.aucc-swatch-active {
    border: 3px solid @accent_color;
}
.aucc-hex-label {
    font-family: monospace;
    font-weight: 600;
    opacity: 0.85;
}
"""


def _rgba_from_hex(hex_color: str) -> Gdk.RGBA:
    rgba = Gdk.RGBA()
    if not rgba.parse(hex_color):
        rgba.parse("#ffffff")
    return rgba


def _hex_from_rgba(rgba: Gdk.RGBA) -> str:
    r = max(0, min(255, round(rgba.red * 255)))
    g = max(0, min(255, round(rgba.green * 255)))
    b = max(0, min(255, round(rgba.blue * 255)))
    return f"#{r:02x}{g:02x}{b:02x}"


class AUCCWindow(Adw.ApplicationWindow):
    """Compact modern Libadwaita control window synced with the system tray."""

    def __init__(
        self,
        application: Adw.Application,
        config: AppConfig,
        on_apply_state: Callable[[KeyboardState], None],
        on_save_profile: Callable[[str, KeyboardState], None],
        on_delete_profile: Callable[[str], None],
        on_apply_profile: Callable[[str], None],
        on_toggle_resume: Callable[[bool], None],
        on_reapply: Callable[[], None],
        on_install_udev: Callable[[], None],
        on_quit: Callable[[], None],
    ):
        super().__init__(application=application, title="Avell RGB Control")
        self.set_default_size(490, 650)
        self.set_size_request(420, 520)

        self._config = config
        self._state = config.current_state.copy()
        self._on_apply_state = on_apply_state
        self._on_save_profile = on_save_profile
        self._on_delete_profile = on_delete_profile
        self._on_apply_profile = on_apply_profile
        self._on_toggle_resume = on_toggle_resume
        self._on_reapply = on_reapply
        self._on_install_udev = on_install_udev
        self._on_quit = on_quit

        self._updating_ui = False
        self._debounce_id: int = 0
        self._swatch_providers: list[Gtk.CssProvider] = []
        self._mono_swatches: dict[str, Gtk.Button] = {}
        self._style_ids = list(STYLE_METADATA.keys())
        self._style_color_codes = [opt[0] for opt in STYLE_COLOR_OPTIONS]
        self._profile_rows: list[Gtk.Widget] = []

        self._install_css()
        self._setup_actions()
        self._build_ui()
        self.sync_from_config(config)

        # Hide to tray instead of quitting when clicking the close button
        self.connect("close-request", self._on_close_request)

    def _install_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_string(SWATCH_CSS)
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _setup_actions(self) -> None:
        reapply_act = Gio.SimpleAction.new("reapply", None)
        reapply_act.connect("activate", lambda *_: self._on_reapply())
        self.add_action(reapply_act)

        udev_act = Gio.SimpleAction.new("install-udev", None)
        udev_act.connect("activate", lambda *_: self._on_install_udev())
        self.add_action(udev_act)

        quit_act = Gio.SimpleAction.new("quit-app", None)
        quit_act.connect("activate", lambda *_: self._on_quit())
        self.add_action(quit_act)

        resume_act = Gio.SimpleAction.new_stateful(
            "restore-resume", None, GLib.Variant.new_boolean(self._config.restore_on_resume)
        )
        resume_act.connect("change-state", self._on_resume_action_changed)
        self.add_action(resume_act)
        self._resume_action = resume_act

    def _on_resume_action_changed(self, action: Gio.SimpleAction, value: GLib.Variant) -> None:
        enabled = value.get_boolean()
        action.set_state(value)
        self._on_toggle_resume(enabled)

    def _on_close_request(self, _window) -> bool:
        self.set_visible(False)
        return True

    def _build_ui(self) -> None:
        self._toast_overlay = Adw.ToastOverlay()
        toolbar_view = Adw.ToolbarView()

        # HeaderBar
        header = Adw.HeaderBar()
        self._title_widget = Adw.WindowTitle(
            title="Avell RGB Control",
            subtitle=describe_state(self._state),
        )
        header.set_title_widget(self._title_widget)

        self._power_switch = Gtk.Switch()
        self._power_switch.set_valign(Gtk.Align.CENTER)
        self._power_switch.set_tooltip_text("Ligar / Desligar iluminação do teclado")
        self._power_switch.connect("notify::active", self._on_power_toggled)
        header.pack_start(self._power_switch)

        menu = Gio.Menu()
        menu.append("Restaurar ao voltar da suspensão", "win.restore-resume")
        menu.append("Reaplicar agora", "win.reapply")
        menu.append("Instalar regra udev (sem sudo)", "win.install-udev")
        menu.append("Sair completamente", "win.quit-app")

        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        menu_btn.set_tooltip_text("Menu")
        header.pack_end(menu_btn)

        toolbar_view.add_top_bar(header)

        # Error banner (hidden by default)
        self._banner = Adw.Banner()
        self._banner.set_revealed(False)
        self._banner.set_button_label("Instalar udev")
        self._banner.connect("button-clicked", lambda *_: self._on_install_udev())

        # Scrollable content
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)

        clamp = Adw.Clamp(maximum_size=540, tightening_threshold=420)
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        main_box.set_margin_top(16)
        main_box.set_margin_bottom(20)
        main_box.set_margin_start(16)
        main_box.set_margin_end(16)

        # Brightness card
        brightness_group = Adw.PreferencesGroup(title="Brilho")
        brightness_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        brightness_box.add_css_class("linked")
        brightness_box.set_homogeneous(True)

        self._brightness_buttons: dict[int, Gtk.ToggleButton] = {}
        prev_btn: Optional[Gtk.ToggleButton] = None
        labels = {1: "1 • Mín", 2: "2 • Médio", 3: "3 • Alto", 4: "4 • Máx"}
        for level in (1, 2, 3, 4):
            btn = Gtk.ToggleButton(label=labels[level])
            if prev_btn is not None:
                btn.set_group(prev_btn)
            prev_btn = btn
            btn.connect("toggled", self._on_brightness_toggled, level)
            self._brightness_buttons[level] = btn
            brightness_box.append(btn)

        brightness_group.add(brightness_box)
        main_box.append(brightness_group)

        # Mode switcher + stack
        mode_group = Adw.PreferencesGroup(title="Modo de Iluminação")
        mode_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

        self._mode_stack = Adw.ViewStack()
        self._mode_stack.connect("notify::visible-child-name", self._on_mode_tab_changed)

        self._mode_switcher = Adw.ViewSwitcher()
        self._mode_switcher.set_stack(self._mode_stack)
        self._mode_switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        mode_container.append(self._mode_switcher)

        self._mode_stack.add_titled_with_icon(
            self._build_mono_page(), "mono", "Cor Única", "color-select-symbolic"
        )
        self._mode_stack.add_titled_with_icon(
            self._build_alt_page(), "alt", "Alternada", "view-dual-symbolic"
        )
        self._mode_stack.add_titled_with_icon(
            self._build_style_page(), "style", "Efeitos", "weather-clear-night-symbolic"
        )
        mode_container.append(self._mode_stack)
        mode_group.add(mode_container)
        main_box.append(mode_group)

        # Profiles section
        self._profiles_group = Adw.PreferencesGroup(
            title="Perfis Salvos",
            description="Salve combinações favoritas para trocar com 1 clique.",
        )
        save_profile_btn = Gtk.Button(label="Salvar atual")
        save_profile_btn.add_css_class("suggested-action")
        save_profile_btn.set_valign(Gtk.Align.CENTER)
        save_profile_btn.connect("clicked", lambda *_: self._prompt_save_profile())
        self._profiles_group.set_header_suffix(save_profile_btn)
        main_box.append(self._profiles_group)

        clamp.set_child(main_box)
        scrolled.set_child(clamp)

        root_vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root_vbox.append(self._banner)
        root_vbox.append(scrolled)

        toolbar_view.set_content(root_vbox)
        self._toast_overlay.set_child(toolbar_view)
        self.set_content(self._toast_overlay)

    def _make_swatch_button(
        self, name: str, hex_code: str, on_click: Callable[[str], None]
    ) -> Gtk.Button:
        btn = Gtk.Button()
        btn.add_css_class("aucc-swatch")
        btn.set_tooltip_text(f"{name.capitalize()} ({hex_code.upper()})")
        provider = Gtk.CssProvider()
        provider.load_from_string(f"button {{ background-color: {hex_code}; background-image: none; }}")
        btn.get_style_context().add_provider(provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self._swatch_providers.append(provider)
        btn.connect("clicked", lambda *_: on_click(hex_code))
        return btn

    def _build_mono_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

        picker_group = Adw.PreferencesGroup()
        row = Adw.ActionRow(
            title="Cor personalizada (RGB)",
            subtitle="Escolha qualquer cor hexadecimal",
        )
        self._mono_hex_label = Gtk.Label(label="#FFFFFF")
        self._mono_hex_label.add_css_class("aucc-hex-label")
        self._mono_hex_label.set_margin_end(8)

        color_dialog = Gtk.ColorDialog(with_alpha=False)
        self._mono_color_btn = Gtk.ColorDialogButton(dialog=color_dialog)
        self._mono_color_btn.set_valign(Gtk.Align.CENTER)
        self._mono_color_btn.connect("notify::rgba", self._on_mono_color_picked)

        row.add_suffix(self._mono_hex_label)
        row.add_suffix(self._mono_color_btn)
        picker_group.add(row)
        box.append(picker_group)

        # Named color swatch grid
        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(10)
        flow.set_min_children_per_line(5)
        flow.set_column_spacing(8)
        flow.set_row_spacing(8)
        flow.set_homogeneous(True)

        for name, hex_code in list_named_colors().items():
            swatch = self._make_swatch_button(name, hex_code, self._on_mono_swatch_clicked)
            self._mono_swatches[hex_code] = swatch
            flow.append(swatch)

        box.append(flow)
        return box

    def _build_alt_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

        orient_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        orient_box.add_css_class("linked")
        orient_box.set_homogeneous(True)

        self._h_alt_btn = Gtk.ToggleButton(label="Horizontal (Linhas)")
        self._v_alt_btn = Gtk.ToggleButton(label="Vertical (Colunas)")
        self._v_alt_btn.set_group(self._h_alt_btn)
        self._h_alt_btn.connect("toggled", self._on_alt_orientation_toggled)
        self._v_alt_btn.connect("toggled", self._on_alt_orientation_toggled)
        orient_box.append(self._h_alt_btn)
        orient_box.append(self._v_alt_btn)
        box.append(orient_box)

        group = Adw.PreferencesGroup()

        row_a = Adw.ActionRow(title="Cor A")
        self._alt_hex_a = Gtk.Label(label="#FFFFFF")
        self._alt_hex_a.add_css_class("aucc-hex-label")
        self._alt_hex_a.set_margin_end(8)
        self._alt_color_a_btn = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False))
        self._alt_color_a_btn.set_valign(Gtk.Align.CENTER)
        self._alt_color_a_btn.connect("notify::rgba", self._on_alt_color_picked)
        row_a.add_suffix(self._alt_hex_a)
        row_a.add_suffix(self._alt_color_a_btn)
        group.add(row_a)

        row_b = Adw.ActionRow(title="Cor B")
        self._alt_hex_b = Gtk.Label(label="#00FFFF")
        self._alt_hex_b.add_css_class("aucc-hex-label")
        self._alt_hex_b.set_margin_end(8)
        self._alt_color_b_btn = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False))
        self._alt_color_b_btn.set_valign(Gtk.Align.CENTER)
        self._alt_color_b_btn.connect("notify::rgba", self._on_alt_color_picked)
        row_b.add_suffix(self._alt_hex_b)
        row_b.add_suffix(self._alt_color_b_btn)
        group.add(row_b)

        box.append(group)

        swap_btn = Gtk.Button(label="Inverter Cores A ↔ B")
        swap_btn.set_halign(Gtk.Align.END)
        swap_btn.connect("clicked", self._on_swap_alt_colors)
        box.append(swap_btn)
        return box

    def _build_style_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        group = Adw.PreferencesGroup()

        style_labels = [STYLE_METADATA[sid]["label"] for sid in self._style_ids]
        self._style_combo = Adw.ComboRow(
            title="Efeito",
            model=Gtk.StringList.new(style_labels),
        )
        self._style_combo.connect("notify::selected", self._on_style_changed)
        group.add(self._style_combo)

        color_labels = [label for _, label, _ in STYLE_COLOR_OPTIONS]
        self._style_color_combo = Adw.ComboRow(
            title="Cor do Efeito",
            subtitle="Nem todos os efeitos aceitam cor única",
            model=Gtk.StringList.new(color_labels),
        )
        self._style_color_combo.connect("notify::selected", self._on_style_changed)
        group.add(self._style_color_combo)

        speed_row = Adw.ActionRow(
            title="Velocidade",
            subtitle="1 = mais rápido • 10 = mais lento",
        )
        self._speed_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, 10, 1)
        self._speed_scale.set_size_request(180, -1)
        self._speed_scale.set_draw_value(True)
        self._speed_scale.set_digits(0)
        self._speed_scale.set_value_pos(Gtk.PositionType.RIGHT)
        self._speed_scale.set_valign(Gtk.Align.CENTER)
        self._speed_scale.connect("value-changed", self._on_speed_changed)
        speed_row.add_suffix(self._speed_scale)
        group.add(speed_row)

        box.append(group)
        return box

    def sync_from_config(self, config: AppConfig) -> None:
        self._updating_ui = True
        try:
            self._config = config
            self._state = config.current_state.copy()
            state = self._state

            self._title_widget.set_subtitle(describe_state(state))
            self._power_switch.set_active(state.mode != "off")
            self._resume_action.set_state(GLib.Variant.new_boolean(config.restore_on_resume))

            btn = self._brightness_buttons.get(state.brightness)
            if btn is not None:
                btn.set_active(True)

            # Mono widgets
            self._mono_color_btn.set_rgba(_rgba_from_hex(state.color))
            self._mono_hex_label.set_text(state.color.upper())
            for hx, swatch in self._mono_swatches.items():
                if state.mode == "mono" and hx == state.color:
                    swatch.add_css_class("aucc-swatch-active")
                else:
                    swatch.remove_css_class("aucc-swatch-active")

            # Alternating widgets
            if state.mode == "v_alt":
                self._v_alt_btn.set_active(True)
            else:
                self._h_alt_btn.set_active(True)
            self._alt_color_a_btn.set_rgba(_rgba_from_hex(state.color))
            self._alt_hex_a.set_text(state.color.upper())
            self._alt_color_b_btn.set_rgba(_rgba_from_hex(state.color_b))
            self._alt_hex_b.set_text(state.color_b.upper())

            # Style widgets
            if state.style in self._style_ids:
                self._style_combo.set_selected(self._style_ids.index(state.style))
            supports_color = STYLE_METADATA.get(state.style, {}).get("supports_color", True)
            self._style_color_combo.set_sensitive(supports_color)
            color_idx = (
                self._style_color_codes.index(state.style_color)
                if state.style_color in self._style_color_codes
                else 0
            )
            self._style_color_combo.set_selected(color_idx)
            self._speed_scale.set_value(state.speed)

            # Active stack tab
            active_mode = state.last_active_mode if state.mode == "off" else state.mode
            if active_mode == "mono":
                self._mode_stack.set_visible_child_name("mono")
            elif active_mode in ("h_alt", "v_alt"):
                self._mode_stack.set_visible_child_name("alt")
            elif active_mode == "style":
                self._mode_stack.set_visible_child_name("style")

            self._rebuild_profiles_list()
        finally:
            self._updating_ui = False

    def _rebuild_profiles_list(self) -> None:
        for row in self._profile_rows:
            self._profiles_group.remove(row)
        self._profile_rows.clear()

        if not self._config.profiles:
            empty_row = Adw.ActionRow(
                title="Nenhum perfil salvo ainda",
                subtitle="Configure as luzes acima e clique em 'Salvar atual'.",
            )
            empty_row.set_sensitive(False)
            self._profiles_group.add(empty_row)
            self._profile_rows.append(empty_row)
            return

        for profile in self._config.profiles:
            row = Adw.ActionRow(
                title=profile.name,
                subtitle=describe_state(profile.state),
            )
            apply_btn = Gtk.Button(label="Aplicar")
            apply_btn.set_valign(Gtk.Align.CENTER)
            apply_btn.connect("clicked", lambda *_, p=profile.name: self._on_apply_profile(p))

            del_btn = Gtk.Button(icon_name="user-trash-symbolic")
            del_btn.add_css_class("flat")
            del_btn.set_valign(Gtk.Align.CENTER)
            del_btn.set_tooltip_text(f"Remover perfil '{profile.name}'")
            del_btn.connect("clicked", lambda *_, p=profile.name: self._on_delete_profile(p))

            row.add_suffix(apply_btn)
            row.add_suffix(del_btn)
            self._profiles_group.add(row)
            self._profile_rows.append(row)

    def show_error(self, message: str, show_udev_action: bool = False) -> None:
        self._banner.set_title(message)
        self._banner.set_button_label("Instalar udev" if show_udev_action else "")
        self._banner.set_revealed(True)

    def clear_error(self) -> None:
        self._banner.set_revealed(False)

    def show_toast(self, message: str) -> None:
        self._toast_overlay.add_toast(Adw.Toast.new(message))

    def _schedule_apply(self, state: KeyboardState, debounce_ms: int = 0) -> None:
        self._state = state
        self._title_widget.set_subtitle(describe_state(state))
        if self._debounce_id:
            GLib.source_remove(self._debounce_id)
            self._debounce_id = 0
        if debounce_ms > 0:
            self._debounce_id = GLib.timeout_add(
                debounce_ms, self._flush_debounced_apply, state
            )
        else:
            self._on_apply_state(state)

    def _flush_debounced_apply(self, state: KeyboardState) -> bool:
        self._debounce_id = 0
        self._on_apply_state(state)
        return False

    # --- Signal Handlers ---

    def _on_power_toggled(self, switch: Gtk.Switch, _pspec) -> None:
        if self._updating_ui:
            return
        if switch.get_active():
            next_state = self._state.copy(mode=self._state.last_active_mode)
        else:
            next_state = self._state.copy(mode="off", last_active_mode=self._state.mode)
        self._schedule_apply(next_state)

    def _on_brightness_toggled(self, btn: Gtk.ToggleButton, level: int) -> None:
        if self._updating_ui or not btn.get_active():
            return
        mode = self._state.last_active_mode if self._state.mode == "off" else self._state.mode
        self._schedule_apply(self._state.copy(mode=mode, brightness=level))

    def _on_mode_tab_changed(self, stack: Adw.ViewStack, _pspec) -> None:
        if self._updating_ui:
            return
        name = stack.get_visible_child_name()
        if name == "mono":
            self._schedule_apply(self._state.copy(mode="mono"))
        elif name == "alt":
            alt_mode = "v_alt" if self._v_alt_btn.get_active() else "h_alt"
            self._schedule_apply(self._state.copy(mode=alt_mode))
        elif name == "style":
            self._schedule_apply(self._state.copy(mode="style"))

    def _on_mono_color_picked(self, btn: Gtk.ColorDialogButton, _pspec) -> None:
        if self._updating_ui:
            return
        hex_color = _hex_from_rgba(btn.get_rgba())
        self._mono_hex_label.set_text(hex_color.upper())
        self._schedule_apply(self._state.copy(mode="mono", color=hex_color), debounce_ms=120)

    def _on_mono_swatch_clicked(self, hex_code: str) -> None:
        self._schedule_apply(self._state.copy(mode="mono", color=hex_code))

    def _on_alt_orientation_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._updating_ui or not btn.get_active():
            return
        alt_mode = "v_alt" if self._v_alt_btn.get_active() else "h_alt"
        self._schedule_apply(self._state.copy(mode=alt_mode))

    def _on_alt_color_picked(self, _btn: Gtk.ColorDialogButton, _pspec) -> None:
        if self._updating_ui:
            return
        hex_a = _hex_from_rgba(self._alt_color_a_btn.get_rgba())
        hex_b = _hex_from_rgba(self._alt_color_b_btn.get_rgba())
        self._alt_hex_a.set_text(hex_a.upper())
        self._alt_hex_b.set_text(hex_b.upper())
        alt_mode = "v_alt" if self._v_alt_btn.get_active() else "h_alt"
        self._schedule_apply(
            self._state.copy(mode=alt_mode, color=hex_a, color_b=hex_b), debounce_ms=120
        )

    def _on_swap_alt_colors(self, _btn: Gtk.Button) -> None:
        alt_mode = "v_alt" if self._v_alt_btn.get_active() else "h_alt"
        self._schedule_apply(
            self._state.copy(mode=alt_mode, color=self._state.color_b, color_b=self._state.color)
        )

    def _on_style_changed(self, _combo: Adw.ComboRow, _pspec) -> None:
        if self._updating_ui:
            return
        style_idx = self._style_combo.get_selected()
        if style_idx >= len(self._style_ids):
            return
        style_id = self._style_ids[style_idx]
        supports_color = STYLE_METADATA.get(style_id, {}).get("supports_color", True)
        self._style_color_combo.set_sensitive(supports_color)
        color_idx = self._style_color_combo.get_selected()
        style_color = (
            self._style_color_codes[color_idx]
            if supports_color and color_idx < len(self._style_color_codes)
            else None
        )
        self._schedule_apply(
            self._state.copy(mode="style", style=style_id, style_color=style_color)
        )

    def _on_speed_changed(self, scale: Gtk.Scale) -> None:
        if self._updating_ui:
            return
        speed = int(round(scale.get_value()))
        self._schedule_apply(self._state.copy(mode="style", speed=speed), debounce_ms=140)

    def _prompt_save_profile(self) -> None:
        entry = Gtk.Entry(placeholder_text="Ex.: Trabalho, Gaming, Noturno...")
        entry.set_activates_default(True)

        if hasattr(Adw, "AlertDialog"):
            dialog = Adw.AlertDialog(
                heading="Salvar Perfil",
                body="Digite um nome para salvar a configuração atual do teclado:",
            )
            dialog.set_extra_child(entry)
            dialog.add_response("cancel", "Cancelar")
            dialog.add_response("save", "Salvar")
            dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
            dialog.set_default_response("save")
            dialog.set_close_response("cancel")

            def _on_response(_dlg, response: str) -> None:
                if response == "save":
                    name = entry.get_text().strip()
                    if name:
                        self._on_save_profile(name, self._state.copy())

            dialog.connect("response", _on_response)
            dialog.present(self)
        else:
            dialog = Adw.MessageDialog(
                transient_for=self,
                heading="Salvar Perfil",
                body="Digite um nome para salvar a configuração atual do teclado:",
            )
            dialog.set_extra_child(entry)
            dialog.add_response("cancel", "Cancelar")
            dialog.add_response("save", "Salvar")
            dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
            dialog.set_default_response("save")

            def _on_msg_response(_dlg, response: str) -> None:
                if response == "save":
                    name = entry.get_text().strip()
                    if name:
                        self._on_save_profile(name, self._state.copy())

            dialog.connect("response", _on_msg_response)
            dialog.present()
