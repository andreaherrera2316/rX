// build.rs — runs on YOUR Mac at compile time (not on the Pico)
//
// Its only job: tell the linker where to find memory.x
// so it knows the RP2040's memory layout.
//
// We use CARGO_MANIFEST_DIR (the package root) instead of "." so
// it works correctly when built from the workspace root.

use std::env;
use std::fs;
use std::path::PathBuf;

fn main() {
    // Copy memory.x into the OUT_DIR so the linker can always find it.
    let out = PathBuf::from(env::var("OUT_DIR").unwrap());
    fs::copy("memory.x", out.join("memory.x")).unwrap();
    println!("cargo:rustc-link-search={}", out.display());
    println!("cargo:rerun-if-changed=memory.x");
}
