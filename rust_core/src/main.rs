use graphrag_core::{scan_repository, search_fts};
use std::env;
use std::path::PathBuf;
use std::process;

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 || args[1] == "--help" || args[1] == "-h" {
        println!("graphrag_core <scan|search> ...");
        return;
    }
    match args[1].as_str() {
        "scan" => {
            let repo = PathBuf::from(args.get(2).map(String::as_str).unwrap_or("."));
            let db = PathBuf::from(
                args.get(3)
                    .map(String::as_str)
                    .unwrap_or(".graphrag/rust_core.db"),
            );
            match scan_repository(&repo, &db) {
                Ok(report) => println!("{}", serde_json::to_string_pretty(&report).unwrap()),
                Err(err) => {
                    eprintln!("graphrag_core error: {err}");
                    process::exit(1);
                }
            }
        }
        "search" => {
            let db = PathBuf::from(
                args.get(2)
                    .map(String::as_str)
                    .unwrap_or(".graphrag/rust_core.db"),
            );
            let query = args.get(3).map(String::as_str).unwrap_or("");
            match search_fts(&db, query, 10) {
                Ok(hits) => println!("{}", serde_json::to_string_pretty(&hits).unwrap()),
                Err(err) => {
                    eprintln!("graphrag_core search error: {err}");
                    process::exit(1);
                }
            }
        }
        other => {
            eprintln!("Unknown command: {other}");
            process::exit(2);
        }
    }
}
