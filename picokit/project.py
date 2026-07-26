from __future__ import annotations

import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import PicokitError
from .peripherals import PERIPHERALS
from .toolchain import (
    env_with_toolchain,
    find_cmake,
    find_executable,
    find_ninja,
    gcc_install_path,
    pico_sdk_install_path,
    missing_toolchain_components,
)

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    import tomli as tomllib  # type: ignore


DEFAULT_CONFIG = "picokit.toml"
SUPPORTED_BOARDS = ("pico", "pico_w", "pico2", "pulsar_rp", "dualmcu_rp")


@dataclass
class BuildConfig:
    """Configuration for a Pico project."""
    project_name: str = "pico_project"
    board: str = "pico"
    build_dir: str = "build"
    sources: list[str] = field(default_factory=lambda: ["main.c"])
    include_dirs: list[str] = field(default_factory=list)
    cmake_args: list[str] = field(default_factory=list)
    
    @property
    def artifact(self) -> str:
        """Get path to the built UF2 file."""
        return f"{self.build_dir}/{self.project_name}.uf2"
    
    @property
    def elf_artifact(self) -> str:
        """Get path to the built ELF file."""
        return f"{self.build_dir}/{self.project_name}.elf"


def load_config(path: Path | None = None) -> BuildConfig:
    """Load project configuration from picokit.toml."""
    config_path = path or Path(DEFAULT_CONFIG)
    if not config_path.exists():
        raise PicokitError(f"Project config not found: {config_path}")

    with config_path.open("rb") as handle:
        data = tomllib.load(handle)

    pico = _section(data, "pico")
    build = _section(data, "build")

    return BuildConfig(
        project_name=str(build.get("name", "pico_project")),
        board=str(pico.get("board", "pico")),
        build_dir=str(build.get("build_dir", "build")),
        sources=[str(item) for item in build.get("sources", ["main.c"])],
        include_dirs=[str(item) for item in build.get("include_dirs", [])],
        cmake_args=[str(item) for item in build.get("cmake_args", [])],
    )


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    """Get a section from config data, return empty dict if not found."""
    section = data.get(name, {})
    if not isinstance(section, dict):
        raise PicokitError(f"[{name}] must be a table in picokit.toml")
    return section


def create_project(
    name: str,
    directory: Path | None = None,
    force: bool = False,
    board: str = "pico",
    peripherals: list[str] | None = None,
    usb_cdc: bool = True,
) -> Path:
    """Create a new Pico project."""
    if board not in SUPPORTED_BOARDS:
        supported = ", ".join(SUPPORTED_BOARDS)
        raise PicokitError(f"Unsupported board: {board}. Supported boards: {supported}.")

    peripherals = peripherals or []
    unknown = [p for p in peripherals if p not in PERIPHERALS]
    if unknown:
        supported = ", ".join(sorted(PERIPHERALS))
        raise PicokitError(
            f"Unknown peripheral(s): {', '.join(unknown)}. Supported: {supported}."
        )

    root = directory or Path(name)
    if root.exists() and any(root.iterdir()) and not force:
        raise PicokitError(f"Directory is not empty: {root}")

    root.mkdir(parents=True, exist_ok=True)
    _write(root / "picokit.toml", _template_config(name, board, peripherals), force)
    _write(
        root / "CMakeLists.txt",
        _template_cmakelists(name, board, peripherals, usb_cdc=usb_cdc),
        force,
    )
    _write(root / "pico_sdk_import.cmake", _template_pico_sdk_import(), force)
    _write(root / "main.c", _template_main_c(board, peripherals), force)
    _write(root / ".gitignore", "build/\n.vscode/\n", force)
    _copy_bundled_files(root, peripherals, force)

    return root


def _copy_bundled_files(root: Path, peripherals: list[str], force: bool) -> None:
    """Copy driver files bundled with a peripheral (e.g. OLED) into the project."""
    for key in peripherals:
        peripheral = PERIPHERALS[key]
        bundle_dir = peripheral.bundle_dir
        if bundle_dir is None:
            continue
        for filename in (*peripheral.extra_sources, *peripheral.extra_headers):
            destination = root / filename
            if destination.exists() and not force:
                continue
            shutil.copy2(bundle_dir / filename, destination)


def _write(path: Path, content: str, force: bool) -> None:
    """Write content to file."""
    if path.exists() and not force:
        return
    # Project templates contain Unicode and must not depend on the host's locale.
    # In particular, Windows commonly defaults to cp1252, which cannot encode the
    # box-drawing characters in the generated CMakeLists.txt.
    path.write_text(content, encoding="utf-8")


def build_project(config_path: Path | None = None, dry_run: bool = False) -> Path:
    """Build a Pico project using CMake."""
    config = load_config(config_path)
    project_dir = (config_path.parent if config_path else Path.cwd()).resolve()
    build_dir = (project_dir / config.build_dir).resolve()
    
    # Check for required tools
    missing = missing_toolchain_components()
    if missing:
        guidance = []
        if any(tool != "cmake" for tool in missing):
            guidance.append("Run 'picokit install' to install managed toolchains.")
        if "cmake" in missing:
            guidance.append("Install CMake 3.20 or newer separately and add it to PATH.")
        raise PicokitError(
            f"Missing required tools: {', '.join(missing)}. {' '.join(guidance)}"
        )
    
    # Configure with CMake
    sdk_path = pico_sdk_install_path()
    gcc_path = gcc_install_path()
    env = env_with_toolchain(gcc_path, sdk_path)
    cmake = find_cmake()
    assert cmake is not None  # Checked by missing_toolchain_components above.
    
    build_dir.mkdir(parents=True, exist_ok=True)
    
    # Determine board-specific flags
    board_def = _get_board_definition(config.board)
    
    cmake_configure_cmd = [
        cmake,
        "-S", str(project_dir),
        "-B", str(build_dir),
        *(["-G", "Ninja"] if sys.platform.startswith("win") else []),
        f"-DPICO_SDK_PATH={sdk_path}",
        f"-DPICO_TOOLCHAIN_PATH={gcc_path}",
        f"-DPICO_BOARD={board_def}",
        *(
            [f"-Dpicotool_DIR={env['picotool_DIR']}"]
            if sys.platform.startswith("win") and "picotool_DIR" in env
            else []
        ),
        *config.cmake_args,
    ]
    
    if not dry_run:
        print(f"Configuring CMake project in {build_dir}...")
        _run_command(cmake_configure_cmd, cwd=project_dir, env=env)
    else:
        print(f"Would run: {' '.join(shlex.quote(str(arg)) for arg in cmake_configure_cmd)}")
    
    # Build with CMake
    cmake_build_cmd = [cmake, "--build", str(build_dir)]
    
    if not dry_run:
        print(f"Building project...")
        _run_command(cmake_build_cmd, cwd=project_dir, env=env)
    else:
        print(f"Would run: {' '.join(shlex.quote(str(arg)) for arg in cmake_build_cmd)}")
    
    artifact = project_dir / config.artifact
    if not dry_run and not artifact.exists():
        raise PicokitError(f"Build completed but artifact not found: {artifact}")
    
    return artifact


def clean_project(config_path: Path | None = None) -> tuple[Path, bool]:
    """Remove the configured build directory for a Pico project."""
    config_path = config_path or Path(DEFAULT_CONFIG)
    config = load_config(config_path)
    project_dir = config_path.parent.resolve()
    build_dir = (project_dir / config.build_dir).resolve()

    try:
        build_dir.relative_to(project_dir)
    except ValueError as exc:
        raise PicokitError(
            f"Refusing to clean a build directory outside the project: {build_dir}"
        ) from exc

    if build_dir == project_dir:
        raise PicokitError("Refusing to clean the project root directory.")

    if not build_dir.exists():
        return build_dir, False
    if not build_dir.is_dir():
        raise PicokitError(f"Build path is not a directory: {build_dir}")

    shutil.rmtree(build_dir)
    return build_dir, True


def _get_board_definition(board: str) -> str:
    """Get the board definition for CMake."""
    board_map = {
        "pico": "pico",
        "pico_w": "pico_w",
        "pico2": "pico2",
        "pulsar_rp": "pico2",
        "dualmcu_rp": "pico",
    }
    return board_map.get(board, "pico")


def flash_project(
    config_path: Path | None = None,
    artifact: Path | None = None,
    probe: str | None = None,
    dry_run: bool = False,
) -> None:
    """Flash the project ELF over SWD using pyOCD."""
    config_path = config_path or Path(DEFAULT_CONFIG)
    config = load_config(config_path)
    project_dir = config_path.parent.resolve()

    firmware = artifact or Path(config.elf_artifact)
    if not firmware.is_absolute():
        firmware = project_dir / firmware
    firmware = firmware.resolve()

    if not dry_run and not firmware.exists():
        raise PicokitError(f"ELF firmware not found: {firmware}. Run 'picokit build' first.")

    target = "rp2350" if config.board in {"pico2", "pulsar_rp"} else "rp2040"
    command = [sys.executable, "-m", "pyocd", "flash", "--target", target]
    if probe:
        command.extend(["--probe", probe])
    command.append(str(firmware))

    if dry_run:
        print(f"Would run: {' '.join(shlex.quote(str(arg)) for arg in command)}")
        return

    print(f"Flashing {firmware} to {target} with pyOCD...")
    _run_command(command, cwd=project_dir)
    print("Flash complete! Target reset and running.")


def _find_pico_mount() -> Path | None:
    """Find Pico mount point in BOOTSEL mode."""
    import platform
    
    system = platform.system()
    
    if system == "Linux":
        # Check common mount points
        candidates = [
            Path("/media") / Path.home().name / "RPI-RP2",
            Path("/run/media") / Path.home().name / "RPI-RP2",
            Path("/mnt/RPI-RP2"),
        ]
        for candidate in candidates:
            if candidate.exists():
                return candidate
    
    elif system == "Darwin":  # macOS
        return Path("/Volumes/RPI-RP2") if Path("/Volumes/RPI-RP2").exists() else None
    
    elif system == "Windows":
        # Check drive letters D: through Z:
        for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
            candidate = Path(f"{letter}:/")
            if candidate.exists() and (candidate / "INFO_UF2.TXT").exists():
                return candidate
    
    return None


def detect_flash(dry_run: bool = False) -> None:
    """List debug probes available to pyOCD."""
    command = [sys.executable, "-m", "pyocd", "list", "--probes"]
    if dry_run:
        print(f"Would run: {' '.join(shlex.quote(str(arg)) for arg in command)}")
    else:
        _run_command(command)


def doctor(strict: bool = False) -> int:
    """Check for required tools."""
    missing = missing_toolchain_components()
    
    if not missing:
        print("✓ All required tools are available")
        print(f"  - ARM GCC: {find_executable('arm-none-eabi-gcc')}")
        print(f"  - Pico SDK: {pico_sdk_install_path()}")
        print(f"  - CMake: {find_cmake()}")
        if sys.platform.startswith("win"):
            print(f"  - Ninja: {find_ninja()}")
        return 0
    
    print("Missing tools:")
    for tool in missing:
        print(f"  ✗ {tool}")
    
    if any(tool != "cmake" for tool in missing):
        print("\nRun 'picokit install' to install managed toolchains.")
    if "cmake" in missing:
        print("Install CMake 3.20 or newer separately and add it to PATH.")
    
    return 1 if strict else 0


def _run_command(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    """Run a command and check for errors."""
    try:
        subprocess.check_call(cmd, cwd=cwd, env=env)
    except subprocess.CalledProcessError as exc:
        raise PicokitError(
            f"Command failed with exit code {exc.returncode}: {' '.join(cmd)}"
        ) from exc
    except OSError as exc:
        raise PicokitError(f"Failed to run command: {exc}") from exc


def _extra_sources_for(peripherals: list[str] | None) -> list[str]:
    """Bundled driver source files (e.g. ssd1306.c) required by selected peripherals."""
    sources: list[str] = []
    for key in peripherals or []:
        for filename in PERIPHERALS[key].extra_sources:
            if filename not in sources:
                sources.append(filename)
    return sources


def _template_config(name: str, board: str, peripherals: list[str] | None = None) -> str:
    """Generate picokit.toml template."""
    sources = ["main.c", *_extra_sources_for(peripherals)]
    sources_list = ", ".join(f'"{source}"' for source in sources)
    return f"""[pico]
board = "{board}"

[build]
name = "{name}"
build_dir = "build"
sources = [{sources_list}]
"""


def _template_cmakelists(
    name: str, board: str, peripherals: list[str] | None = None, usb_cdc: bool = True
) -> str:
    """Generate CMakeLists.txt template."""
    board_lib = "\n    pico_cyw43_arch_none" if board == "pico_w" else ""
    cmake_board = _get_board_definition(board)

    default_libs = {"pico_stdlib", "hardware_gpio"}
    extra_libs = []
    for key in peripherals or []:
        lib = PERIPHERALS[key].lib
        if lib not in default_libs and lib not in extra_libs:
            extra_libs.append(lib)
    extra_libs_block = "".join(f"\n    {lib}" for lib in extra_libs)

    sources = ["main.c", *_extra_sources_for(peripherals)]
    sources_list = " ".join(f'"{source}"' for source in sources)
    usb_flag = 1 if usb_cdc else 0
    uart_flag = 0 if usb_cdc else 1

    return f"""cmake_minimum_required(VERSION 3.20)

include(pico_sdk_import.cmake)

# ─────────────────────────────────────────────
# PROJECT CONFIGURATION
# Automatically generated by picokit
# ─────────────────────────────────────────────
set(PROJECT_NAME    "{name}")
set(PROJECT_SOURCES {sources_list})
set(PICO_BOARD      "{cmake_board}")

set(PROJECT_LIBS
    pico_stdlib
    hardware_gpio{board_lib}{extra_libs_block}
)
# ─────────────────────────────────────────────
# DO NOT MODIFY BELOW THIS LINE
# ─────────────────────────────────────────────

project(${{PROJECT_NAME}} C CXX ASM)

pico_sdk_init()

add_executable(${{PROJECT_NAME}} ${{PROJECT_SOURCES}})

target_link_libraries(${{PROJECT_NAME}} ${{PROJECT_LIBS}})

pico_add_extra_outputs(${{PROJECT_NAME}})

pico_enable_stdio_usb(${{PROJECT_NAME}} {usb_flag})
pico_enable_stdio_uart(${{PROJECT_NAME}} {uart_flag})
"""


def _template_pico_sdk_import() -> str:
    """Generate a local Pico SDK import shim for the managed SDK."""
    return """if(NOT DEFINED ENV{PICO_SDK_PATH})
    message(FATAL_ERROR "PICO_SDK_PATH is not set. Run the build with 'picokit build'.")
endif()

include($ENV{PICO_SDK_PATH}/external/pico_sdk_import.cmake)
"""


def _template_main_c(board: str, peripherals: list[str] | None = None) -> str:
    """Generate main.c template."""
    selected = [PERIPHERALS[key] for key in (peripherals or []) if key in PERIPHERALS]
    includes_block = "".join(f"\n{p.include}" for p in selected)
    init_block = "".join(f"\n{p.init}" for p in selected)

    if board == "pico_w":
        return f"""#include <stdio.h>
#include "pico/stdlib.h"
#include "pico/cyw43_arch.h"{includes_block}

int main() {{
    stdio_init_all();{init_block}

    if (cyw43_arch_init()) {{
        printf("Wi-Fi init failed\\n");
        return -1;
    }}

    while (true) {{
        cyw43_arch_gpio_put(CYW43_WL_GPIO_LED_PIN, 1);
        sleep_ms(500);
        cyw43_arch_gpio_put(CYW43_WL_GPIO_LED_PIN, 0);
        sleep_ms(500);
    }}
}}
"""
    else:
        return f"""#include <stdio.h>
#include "pico/stdlib.h"{includes_block}

int main() {{
    stdio_init_all();{init_block}

    const uint LED_PIN = 25;
    gpio_init(LED_PIN);
    gpio_set_dir(LED_PIN, GPIO_OUT);

    while (true) {{
        gpio_put(LED_PIN, 1);
        sleep_ms(500);
        gpio_put(LED_PIN, 0);
        sleep_ms(500);
    }}
}}
"""
