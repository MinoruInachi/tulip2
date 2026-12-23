/* tx.ld -- how an exclusive app is laid out (docs/exec_design.md).
 *
 * ONE block starting at address 0: code, constants, data, then the
 * zeroed tail. The loader copies it wherever it found room and adds
 * that address to each word tools/mktx.py listed, so nothing in here
 * may depend on where it ends up -- hence -fPIE and -pie.
 */
ENTRY(tx_main)
SECTIONS {
  . = 0;
  .text : { *(.text .text.*) }
  .rodata : { KEEP(*(.rodata.tulip_tx_icon)) *(.rodata .rodata.* .srodata .srodata.*) }
  .data : { *(.data.rel.ro .data.rel.ro.*) *(.got .got.*) *(.data .data.* .sdata .sdata.*) }
  .dynamic : { *(.dynamic) }
  .rela.dyn : { *(.rela.*) }
  .dynsym : { *(.dynsym) } .dynstr : { *(.dynstr) } .hash : { *(.hash) } .gnu.hash : { *(.gnu.hash) }
  . = ALIGN(8);
  __bss_start = .;
  .bss : { *(.bss .bss.* .sbss .sbss.* COMMON) }
  . = ALIGN(8);
  __end = .;
  /DISCARD/ : { *(.comment) *(.riscv.attributes) *(.eh_frame*) *(.note*) *(.interp) }
}
