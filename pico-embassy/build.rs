// build.rs — runs on YOUR Mac at compile time (not on the Pico)
//
// Its only job: tell the linker where to find memory.x
// so it knows the RP2040's memory layout.

fn main() {
    println!("cargo:rustc-link-search=.");
}
