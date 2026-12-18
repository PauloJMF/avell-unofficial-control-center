# avell-unofficial-control-center (AUCC)

Driver em espaço de usuário, CLI e interface gráfica Linux (GTK4/Libadwaita + ícone na bandeja do sistema) para controlar o teclado RGB **Integrated Technology Express ITE Device(8291) Rev 0.03 (`048d:ce00`)** presente em notebooks Avell / Tongfang e barebones compatíveis.

## Recursos

- **Zero `sudo` no uso diário**: remoção completa de `elevate`/`sudo`; utiliza acesso direto via `udev` (`TAG+="uaccess"`).
- **Interface gráfica moderna (GTK4 + Libadwaita)** e **ícone na bandeja do sistema (System Tray / StatusNotifierItem)**:
  - Compatível com KDE Plasma 6 (Wayland/X11), GNOME (com extensão AppIndicator), XFCE, Waybar etc.
  - **Clique esquerdo**: abre/oculta a janela de controle completo.
  - **Clique direito**: menu rápido (ligar/desligar, brilho 1–4, cores rápidas, efeitos rápidos e perfis salvos).
  - **Scroll no ícone**: ajusta o brilho (1–4) diretamente pela barra de tarefas.
- **Cores RGB personalizadas (`#RRGGBB`)** via seletor de cor e CLI, além das 20 cores nomeadas.
- **Modos suportados**: Cor Única, Alternada Horizontal (`-H`), Alternada Vertical (`-V`), 12 Efeitos pré-definidos (com cor e velocidade) e Desligar.
- **Perfis salvos** para alternar configurações com 1 clique ou via CLI (`--profile`).
- **Persistência segura (sem desgaste de flash do controlador)**:
  1. Estado persistido em `~/.config/aucc/config.json` e restaurado no login via `systemd --user` (`aucc-restore.service`).
  2. Restauração automática ao acordar da suspensão/hibernação via `org.freedesktop.login1` (`PrepareForSleep`).
  3. Gravação na flash/EEPROM do chip (`save_changes=0x01`) desativada por padrão (`0x00`), disponível de forma opcional via CLI com `--save-to-chip`.
- **Compatível com distros imutáveis** (Bazzite, Fedora Kinoite / Silverblue) e tradicionais (Fedora, Ubuntu, Arch etc.).

## Compatibilidade

Para verificar se o seu notebook possui o controlador suportado:

```bash
lsusb | grep -i 048d:ce00
```

Saída esperada:

```text
Bus 001 Device 003: ID 048d:ce00 Integrated Technology Express, Inc. ITE Device(8291)
```

> **Nota:** se você tiver **ITE Device(8291) Rev 0.02**, veja [Project StarBeat](https://github.com/kirainmoe/project-starbeat).

Modelos compatíveis conhecidos incluem Tongfang GK5CN5Z / GK5CN6Z / GK5CQ7Z / GK5CP0Z, Avell G1550 FOX / G1513 FOX-7 / A65 / A52, Schenker XMG Neo 15, PCSpecialist Recoil II/III, Eluktronics Mech 15 G2, Monster Tulpar T5, entre outros.

## Instalação (Linux — recomendado)

Para instalar (ou reinstalar após uma formatação):

```bash
git clone https://github.com/PauloJMF/avell-unofficial-control-center.git
cd avell-unofficial-control-center
./scripts/install.sh
```

O instalador:
1. Cria um ambiente isolado em `~/.local/share/aucc/venv` (reaproveitando `PyGObject`/`GTK4`/`Libadwaita` do sistema).
2. Disponibiliza `aucc` e `aucc-gui` em `~/.local/bin/`.
3. Instala o atalho no menu de aplicativos e o autostart minimizado na bandeja (`~/.config/autostart/`).
4. Habilita `aucc-restore.service` no `systemd --user` para restaurar a iluminação a cada reinício.
5. Verifica automaticamente se você já tem permissão USB (ex.: no Bazzite via `openrgb-udev-rules`, **nenhum `sudo` é necessário**).

Se a sua distro ainda não conceder permissão ao dispositivo `048d:ce00`, execute uma única vez:

```bash
aucc --install-udev
```

Para desinstalar:

```bash
./scripts/uninstall.sh
```

## Uso

### Interface Gráfica + Bandeja do Sistema

```bash
aucc-gui              # Abre a janela de controle e mantém o ícone na bandeja
aucc-gui --minimized  # Inicia direto na bandeja do sistema
```

### Linha de Comando (CLI)

```bash
# Cor única (nomeada ou hexadecimal #RRGGBB) com brilho 1..4
aucc -c green -b 4
aucc -c "#00ff88" -b 4

# Cores alternadas horizontais (-H) ou verticais (-V)
aucc -H pink teal -b 4
aucc -V "#ff0055" "#00ccff" -b 3

# Efeitos pré-definidos com cor opcional (r, o, y, g, b, t, p) e velocidade (1..10)
aucc -s rainbow -b 4 --speed 5
aucc -s breathingb -b 3 --speed 6
aucc -s rippler -b 4

# Ajustar apenas o brilho mantendo o modo atual
aucc -b 2

# Desligar iluminação
aucc -d

# Salvar e aplicar perfis
aucc -c "#ff6600" -b 3 --save-profile Noturno
aucc --list-profiles
aucc --profile Noturno

# Ver status atual e restaurar último estado salvo
aucc --status
aucc --restore
```

## Testes

```bash
~/.local/share/aucc/venv/bin/python -m unittest discover -s aucc/tests -v
```
