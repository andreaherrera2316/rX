/* Memory layout for the RP2040 chip
 *
 * This tells the linker WHERE to put your code and data
 * in the chip's physical memory.
 *
 * BOOT2 = first 256 bytes of flash, runs on power-up to configure
 *         the external flash chip. You don't write this — it's provided.
 * FLASH = where your compiled program lives (survives power off)
 * RAM   = where variables live at runtime (lost on power off)
 */
MEMORY {
    BOOT2 : ORIGIN = 0x10000000, LENGTH = 0x100
    FLASH : ORIGIN = 0x10000100, LENGTH = 2048K - 0x100
    RAM   : ORIGIN = 0x20000000, LENGTH = 256K
}

EXTERN(BOOT2_FIRMWARE)

SECTIONS {
    .boot2 ORIGIN(BOOT2) : {
        KEEP(*(.boot2));
    } > BOOT2
} INSERT BEFORE .text;
