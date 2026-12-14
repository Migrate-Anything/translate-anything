use std::env;
use std::process;

use tiny_calc::{show, sum};

fn main() {
    let Some(list) = env::args().nth(1) else {
        eprintln!("usage: tinycalc LIST");
        process::exit(2);
    };
    match sum(&list) {
        Ok(total) => println!("{}", show(total)),
        Err(e) => {
            eprintln!("error: {e}");
            process::exit(1);
        }
    }
}
