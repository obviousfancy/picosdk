from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "assets"


@dataclass(frozen=True)
class Peripheral:
    label: str
    lib: str
    include: str
    init: str
    brief: str
    # Peripherals that bundle a driver (e.g. OLED) set these so create_project()
    # can copy real source files into the generated project instead of just
    # emitting an #include and a comment stub.
    bundle: str | None = None
    extra_sources: tuple[str, ...] = field(default_factory=tuple)
    extra_headers: tuple[str, ...] = field(default_factory=tuple)
    attribution: str | None = None

    @property
    def bundle_dir(self) -> Path | None:
        return (ASSETS_DIR / self.bundle) if self.bundle else None


PERIPHERALS: dict[str, Peripheral] = {
    "gpio": Peripheral(
        label="GPIO",
        lib="hardware_gpio",
        include='#include "hardware/gpio.h"',
        init="    // gpio_init(PIN);\n    // gpio_set_dir(PIN, GPIO_OUT);",
        brief="GPIO - digital input/output pin control",
    ),
    "pwm": Peripheral(
        label="PWM",
        lib="hardware_pwm",
        include='#include "hardware/pwm.h"',
        init="    // uint slice = pwm_gpio_to_slice_num(PIN);\n    // pwm_set_enabled(slice, true);",
        brief="PWM - variable pulse-width signal",
    ),
    "i2c": Peripheral(
        label="I2C",
        lib="hardware_i2c",
        include='#include "hardware/i2c.h"',
        init=(
            "    // i2c_init(i2c0, 100 * 1000);\n"
            "    // gpio_set_function(PIN_SDA, GPIO_FUNC_I2C);\n"
            "    // gpio_set_function(PIN_SCL, GPIO_FUNC_I2C);"
        ),
        brief="I2C - 2-wire serial bus (SDA/SCL)",
    ),
    "spi": Peripheral(
        label="SPI",
        lib="hardware_spi",
        include='#include "hardware/spi.h"',
        init=(
            "    // spi_init(spi0, 1000 * 1000);\n"
            "    // gpio_set_function(PIN_SCK,  GPIO_FUNC_SPI);\n"
            "    // gpio_set_function(PIN_MOSI, GPIO_FUNC_SPI);\n"
            "    // gpio_set_function(PIN_MISO, GPIO_FUNC_SPI);"
        ),
        brief="SPI - 4-wire serial bus (SCK/MOSI/MISO/CS)",
    ),
    "uart": Peripheral(
        label="UART",
        lib="hardware_uart",
        include='#include "hardware/uart.h"',
        init="    // uart_init(uart0, 115200);",
        brief="UART - asynchronous serial communication",
    ),
    "adc": Peripheral(
        label="ADC",
        lib="hardware_adc",
        include='#include "hardware/adc.h"',
        init="    // adc_init();\n    // adc_gpio_init(26); // GP26 = ADC0",
        brief="ADC - analog to digital conversion",
    ),
    "timer": Peripheral(
        label="TIMER",
        lib="hardware_timer",
        include='#include "hardware/timer.h"',
        init=(
            "    // Use sleep_ms()/sleep_us() from pico_stdlib\n"
            "    // or configure alarms with hardware_alarm_*"
        ),
        brief="TIMER - hardware timers and alarms",
    ),
    "irq": Peripheral(
        label="IRQ",
        lib="hardware_irq",
        include='#include "hardware/irq.h"',
        init=(
            "    // irq_set_exclusive_handler(IRQ_NUM, handler);\n"
            "    // irq_set_enabled(IRQ_NUM, true);"
        ),
        brief="IRQ - hardware interrupts",
    ),
    "multicore": Peripheral(
        label="MultiCore",
        lib="pico_multicore",
        include='#include "pico/multicore.h"',
        init=(
            "    // multicore_launch_core1(core1_entry);\n"
            "    // multicore_fifo_push_blocking(&data);"
        ),
        brief="MultiCore - run code on the second CPU core",
    ),
    "pio": Peripheral(
        label="PIO",
        lib="hardware_pio",
        include='#include "hardware/pio.h"\n#include "hardware/clocks.h"',
        init=(
            "    // PIO pio = pio0;\n"
            "    // uint offset = pio_add_program(pio, &program);"
        ),
        brief="PIO - programmable I/O state machines",
    ),
    "oled": Peripheral(
        label="OLED (SSD1306)",
        lib="hardware_i2c",
        include='#include "ssd1306.h"',
        init=(
            "    i2c_init(i2c1, 400 * 1000);\n"
            "    gpio_set_function(2, GPIO_FUNC_I2C); // SDA, change if wired elsewhere\n"
            "    gpio_set_function(3, GPIO_FUNC_I2C); // SCL, change if wired elsewhere\n"
            "    ssd1306_t oled;\n"
            "    ssd1306_init(&oled, 128, 64, 0x3C, i2c1);\n"
            "    ssd1306_clear(&oled);\n"
            '    ssd1306_draw_string(&oled, 0, 0, 1, "Hello, picokit!");\n'
            "    ssd1306_show(&oled);"
        ),
        brief="OLED (SSD1306) - I2C monochrome display, bundles a driver",
        bundle="oled",
        extra_sources=("ssd1306.c",),
        extra_headers=("ssd1306.h", "font.h"),
        attribution="OLED driver: pico-ssd1306 by David Schramm (MIT) "
        "- https://github.com/daschr/pico-ssd1306",
    ),
}
