"""
Copyright (c) 2019, Rodrigo Gomes.
Distributed under the terms of the MIT License.
The full license is in the file LICENSE, distributed with this software.
Created on May 22, 2019
@author: @rodgomesc
"""

from __future__ import annotations

import argparse
import sys
import textwrap
from typing import Optional, Sequence

from aucc.core.colors import _colors_available, normalize_color_hex
from aucc.core.config import AUCCService, KeyboardState, describe_state
from aucc.core.controller import (
    ControlCenter,
    brightness_map,
    colours,
    get_code,
    get_light_style_code,
    parse_style_string,
    programs,
)
from aucc.core.handler import AUCCError
from aucc.core.udev import has_usb_write_permission, install_udev_rule

__all__ = [
    "ControlCenter",
    "brightness_map",
    "colours",
    "get_code",
    "get_light_style_code",
    "main",
    "programs",
]


def build_parser() -> argparse.ArgumentParser:
    colors_list = "|".join(_colors_available.keys())
    parser = argparse.ArgumentParser(
        prog="aucc",
        description=textwrap.dedent(
            f"""
            Avell Unofficial Control Center — controle RGB para ITE 8291 (sem sudo).

            Forneça pelo menos uma das opções [-c|-H|-V|-s|-b|-d|--restore|--profile|--gui].

            Cores nomeadas disponíveis:
            [{colors_list}]
            Ou qualquer cor hexadecimal RGB no formato #RRGGBB (ex.: #00ff88).
            """
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "-c",
        "--color",
        help="Define uma cor única para todas as teclas (nome ou #RRGGBB).",
    )
    parser.add_argument(
        "-b",
        "--brightness",
        help="Define o brilho (1 mínimo .. 4 máximo).",
        type=int,
        choices=range(1, 5),
    )
    parser.add_argument(
        "-H",
        "--h-alt",
        nargs=2,
        metavar=("COLOR_A", "COLOR_B"),
        help="Cores alternadas horizontais (nomes ou #RRGGBB).",
    )
    parser.add_argument(
        "-V",
        "--v-alt",
        nargs=2,
        metavar=("COLOR_A", "COLOR_B"),
        help="Cores alternadas verticais (nomes ou #RRGGBB).",
    )
    parser.add_argument(
        "-s",
        "--style",
        help=(
            "Estilo/efeito pré-definido: rainbow, marquee, wave, raindrop, aurora, random, "
            "reactive, breathing, ripple, reactiveripple, reactiveaurora, fireworks. "
            "Sufixo opcional de cor (r, o, y, g, b, t, p), ex.: rippler, breathingb."
        ),
    )
    parser.add_argument(
        "--speed",
        type=int,
        choices=range(1, 11),
        help="Velocidade do efeito (1 mais rápido .. 10 mais lento).",
    )
    parser.add_argument(
        "-d",
        "--disable",
        action="store_true",
        help="Desliga a iluminação do teclado.",
    )
    parser.add_argument(
        "--restore",
        action="store_true",
        help="Reaplica o último estado salvo em ~/.config/aucc/config.json.",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Aplica sem sobrescrever o estado salvo em disco.",
    )
    parser.add_argument(
        "--save-to-chip",
        action="store_true",
        help="Também grava o estado na memória flash do chip ITE 8291 (desativado por padrão).",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Exibe o estado atual salvo e o status de permissão USB.",
    )
    parser.add_argument(
        "--profile",
        metavar="NAME",
        help="Aplica um perfil salvo pelo nome.",
    )
    parser.add_argument(
        "--save-profile",
        metavar="NAME",
        help="Salva o estado aplicado (ou atual) como um perfil nomeado.",
    )
    parser.add_argument(
        "--list-profiles",
        action="store_true",
        help="Lista os perfis salvos.",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Abre a interface gráfica GTK4 + bandeja do sistema.",
    )
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="Usado com --gui: inicia minimizado na bandeja do sistema.",
    )
    parser.add_argument(
        "--install-udev",
        action="store_true",
        help="Instala a regra udev (/etc/udev/rules.d/99-aucc-ite8291.rules) para acesso sem sudo.",
    )
    return parser


def main(
    argv: Optional[Sequence[str]] = None,
    service: Optional[AUCCService] = None,
) -> int:
    parser = build_parser()
    parsed = parser.parse_args(argv)

    if parsed.gui:
        from aucc.ui.app import main as gui_main

        gui_args = ["--minimized"] if parsed.minimized else []
        return int(gui_main(gui_args) or 0)

    if parsed.install_udev:
        ok, message = install_udev_rule(prefer_gui=False)
        stream = sys.stdout if ok else sys.stderr
        print(message, file=stream)
        return 0 if ok else 1

    svc = service or AUCCService()

    if parsed.status:
        cfg = svc.load_config()
        perm = has_usb_write_permission()
        perm_str = (
            "OK (acesso sem sudo)"
            if perm is True
            else ("SEM PERMISSÃO (execute: aucc --install-udev)" if perm is False else "Dispositivo não detectado")
        )
        print(f"Estado salvo : {describe_state(cfg.current_state)}")
        print(f"Arquivo      : {svc.config_manager.path}")
        print(f"Perfis       : {len(cfg.profiles)}")
        print(f"Permissão USB: {perm_str}")
        return 0

    if parsed.list_profiles:
        cfg = svc.load_config()
        if not cfg.profiles:
            print("Nenhum perfil salvo.")
        else:
            for profile in cfg.profiles:
                print(f"- {profile.name}: {describe_state(profile.state)}")
        return 0

    persist = not parsed.no_save
    save_to_chip = bool(parsed.save_to_chip) and not parsed.no_save

    try:
        if parsed.restore:
            restored = svc.restore_state()
            if restored is None:
                print("Nenhum estado salvo encontrado para restaurar.")
            return 0

        if parsed.profile:
            state = svc.apply_profile(
                parsed.profile, persist=persist, save_to_chip=save_to_chip
            )
            if parsed.save_profile:
                svc.save_profile(parsed.save_profile, state)
            return 0

        current = svc.get_state()
        target_state: Optional[KeyboardState] = None

        if parsed.disable:
            target_state = current.copy(
                mode="off",
                last_active_mode=current.mode if current.mode != "off" else current.last_active_mode,
            )
        elif parsed.style:
            program, style_color = parse_style_string(parsed.style)
            brightness = parsed.brightness if parsed.brightness is not None else current.brightness
            speed = parsed.speed if parsed.speed is not None else current.speed
            target_state = current.copy(
                mode="style",
                style=program,
                style_color=style_color,
                brightness=brightness,
                speed=speed,
            )
        elif parsed.color:
            brightness = parsed.brightness if parsed.brightness is not None else 4
            target_state = current.copy(
                mode="mono",
                color=normalize_color_hex(parsed.color),
                brightness=brightness,
            )
        elif parsed.h_alt:
            brightness = parsed.brightness if parsed.brightness is not None else 4
            target_state = current.copy(
                mode="h_alt",
                color=normalize_color_hex(parsed.h_alt[0]),
                color_b=normalize_color_hex(parsed.h_alt[1]),
                brightness=brightness,
            )
        elif parsed.v_alt:
            brightness = parsed.brightness if parsed.brightness is not None else 4
            target_state = current.copy(
                mode="v_alt",
                color=normalize_color_hex(parsed.v_alt[0]),
                color_b=normalize_color_hex(parsed.v_alt[1]),
                brightness=brightness,
            )
        elif parsed.brightness is not None:
            active_mode = current.last_active_mode if current.mode == "off" else current.mode
            target_state = current.copy(mode=active_mode, brightness=parsed.brightness)
        elif parsed.save_profile:
            svc.save_profile(parsed.save_profile, current)
            print(f"Perfil '{parsed.save_profile}' salvo.")
            return 0
        else:
            parser.print_help(sys.stderr)
            return 2

        applied = svc.apply_state(target_state, persist=persist, save_to_chip=save_to_chip)
        if parsed.save_profile:
            svc.save_profile(parsed.save_profile, applied)
        return 0

    except (AUCCError, ValueError, KeyError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
