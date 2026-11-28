use std::path::PathBuf;
fn main() {
    let p = PathBuf::from(std::env::args().nth(1).expect("path"));
    match niri_config::Config::load(&p).config {
        Ok(_) => println!("VALID"),
        Err(e) => { eprintln!("{e:?}"); std::process::exit(1) }
    }
}
