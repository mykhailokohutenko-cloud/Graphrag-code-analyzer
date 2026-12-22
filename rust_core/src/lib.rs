use ignore::WalkBuilder;
use rayon::prelude::*;
use rusqlite::{params, Connection};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::Instant;
use tree_sitter::Parser;

#[derive(Debug, Serialize)]
pub struct ScanReport {
    pub repo_path: String,
    pub db_path: String,
    pub files_scanned: usize,
    pub files_updated: usize,
    pub symbols_extracted: usize,
    pub tombstones_removed: usize,
    pub elapsed_ms: f64,
}

#[derive(Debug, Serialize)]
pub struct SearchHit {
    pub file_path: String,
    pub rank: f64,
    pub snippet: String,
}

#[derive(Debug, Serialize)]
pub struct SymbolRecord {
    pub id: String,
    pub name: String,
    pub entity_type: String,
    pub file_path: String,
    pub lineno: usize,
    pub end_lineno: usize,
}

#[derive(Debug)]
struct FileDigest {
    rel_path: String,
    sha256: String,
    size_bytes: usize,
    text_content: Option<String>,
    symbols: Vec<SymbolRecord>,
}

fn sha256_hex(bytes: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    format!("{:x}", hasher.finalize())
}

fn is_probably_text(bytes: &[u8]) -> bool {
    let check_len = bytes.len().min(1024);
    !bytes[..check_len].contains(&0)
}

fn extract_symbols(rel_path: &str, source: &str) -> Vec<SymbolRecord> {
    let ext = Path::new(rel_path)
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();

    let mut parser = Parser::new();
    let is_py = ext == "py";
    let is_js = matches!(ext.as_str(), "js" | "jsx" | "mjs" | "cjs");
    if is_py {
        if parser
            .set_language(&tree_sitter_python::LANGUAGE.into())
            .is_err()
        {
            return Vec::new();
        }
    } else if is_js {
        if parser
            .set_language(&tree_sitter_javascript::LANGUAGE.into())
            .is_err()
        {
            return Vec::new();
        }
    } else {
        return Vec::new();
    }

    let Some(tree) = parser.parse(source, None) else {
        return Vec::new();
    };
    let mut out = Vec::new();
    let bytes = source.as_bytes();
    let mut stack = vec![tree.root_node()];
    while let Some(node) = stack.pop() {
        let kind = node.kind();
        let entity_type = if kind == "class_definition" || kind == "class_declaration" {
            Some("class")
        } else if kind == "function_definition" || kind == "function_declaration" {
            Some("function")
        } else if kind == "method_definition" {
            Some("method")
        } else {
            None
        };

        if let Some(etype) = entity_type {
            if let Some(name_node) = node.child_by_field_name("name") {
                if let Ok(name) = name_node.utf8_text(bytes) {
                    if !name.is_empty() {
                        out.push(SymbolRecord {
                            id: format!("{rel_path}::{name}"),
                            name: name.to_string(),
                            entity_type: etype.to_string(),
                            file_path: rel_path.to_string(),
                            lineno: node.start_position().row + 1,
                            end_lineno: node.end_position().row + 1,
                        });
                    }
                }
            }
        }

        let mut cursor = node.walk();
        for child in node.children(&mut cursor) {
            stack.push(child);
        }
    }
    out
}

pub fn init_wal_db(conn: &Connection) -> rusqlite::Result<()> {
    conn.execute_batch(
        "PRAGMA journal_mode=WAL;
         PRAGMA synchronous=NORMAL;
         CREATE TABLE IF NOT EXISTS rust_files (
             file_path TEXT PRIMARY KEY,
             sha256 TEXT NOT NULL,
             size_bytes INTEGER NOT NULL,
             updated_at INTEGER NOT NULL
         );
         CREATE TABLE IF NOT EXISTS rust_symbols (
             id TEXT PRIMARY KEY,
             name TEXT NOT NULL,
             entity_type TEXT NOT NULL,
             file_path TEXT NOT NULL,
             lineno INTEGER NOT NULL,
             end_lineno INTEGER NOT NULL
         );
         CREATE INDEX IF NOT EXISTS idx_rust_symbols_file ON rust_symbols(file_path);
         CREATE VIRTUAL TABLE IF NOT EXISTS rust_fts USING fts5(
             file_path,
             content,
             tokenize='unicode61'
         );",
    )
}

pub fn scan_repository(
    repo_dir: &Path,
    db_path: &Path,
) -> Result<ScanReport, Box<dyn std::error::Error>> {
    let t0 = Instant::now();
    let resolved = fs::canonicalize(repo_dir)?;
    if let Some(parent) = db_path.parent() {
        fs::create_dir_all(parent)?;
    }

    let paths: Vec<PathBuf> = WalkBuilder::new(&resolved)
        .hidden(true)
        .git_ignore(true)
        .build()
        .filter_map(|e| e.ok())
        .filter(|e| e.file_type().map(|ft| ft.is_file()).unwrap_or(false))
        .map(|e| e.into_path())
        .collect();

    let digests: Vec<FileDigest> = paths
        .par_iter()
        .filter_map(|p| {
            let bytes = fs::read(p).ok()?;
            if bytes.len() > 2 * 1024 * 1024 {
                return None;
            }
            let rel = p
                .strip_prefix(&resolved)
                .ok()?
                .to_string_lossy()
                .replace('\\', "/");
            let text_content = if is_probably_text(&bytes) {
                Some(String::from_utf8_lossy(&bytes).into_owned())
            } else {
                None
            };
            let symbols = text_content
                .as_deref()
                .map(|src| extract_symbols(&rel, src))
                .unwrap_or_default();
            Some(FileDigest {
                rel_path: rel,
                sha256: sha256_hex(&bytes),
                size_bytes: bytes.len(),
                text_content,
                symbols,
            })
        })
        .collect();

    let mut conn = Connection::open(db_path)?;
    init_wal_db(&conn)?;

    let mut existing: HashSet<String> = HashSet::new();
    {
        let mut stmt = conn.prepare("SELECT file_path FROM rust_files")?;
        let rows = stmt.query_map([], |r| r.get::<_, String>(0))?;
        for r in rows {
            existing.insert(r?);
        }
    }

    let current_set: HashSet<String> = digests.iter().map(|d| d.rel_path.clone()).collect();
    let tombstones: Vec<String> = existing.difference(&current_set).cloned().collect();

    let tx = conn.transaction()?;
    for gone in &tombstones {
        tx.execute("DELETE FROM rust_files WHERE file_path = ?1", params![gone])?;
        tx.execute("DELETE FROM rust_symbols WHERE file_path = ?1", params![gone])?;
        tx.execute("DELETE FROM rust_fts WHERE file_path = ?1", params![gone])?;
    }

    let mut updated = 0usize;
    let mut total_symbols = 0usize;
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);

    for d in &digests {
        total_symbols += d.symbols.len();
        let prev: Option<String> = tx
            .query_row(
                "SELECT sha256 FROM rust_files WHERE file_path = ?1",
                params![&d.rel_path],
                |r| r.get(0),
            )
            .ok();
        if prev.as_deref() != Some(&d.sha256) {
            tx.execute(
                "INSERT OR REPLACE INTO rust_files(file_path, sha256, size_bytes, updated_at) VALUES (?1, ?2, ?3, ?4)",
                params![&d.rel_path, &d.sha256, d.size_bytes as i64, now],
            )?;
            tx.execute("DELETE FROM rust_symbols WHERE file_path = ?1", params![&d.rel_path])?;
            for sym in &d.symbols {
                tx.execute(
                    "INSERT OR REPLACE INTO rust_symbols(id, name, entity_type, file_path, lineno, end_lineno) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
                    params![
                        &sym.id,
                        &sym.name,
                        &sym.entity_type,
                        &sym.file_path,
                        sym.lineno as i64,
                        sym.end_lineno as i64
                    ],
                )?;
            }
            tx.execute("DELETE FROM rust_fts WHERE file_path = ?1", params![&d.rel_path])?;
            if let Some(txt) = &d.text_content {
                tx.execute(
                    "INSERT INTO rust_fts(file_path, content) VALUES (?1, ?2)",
                    params![&d.rel_path, txt],
                )?;
            }
            updated += 1;
        }
    }
    tx.commit()?;

    Ok(ScanReport {
        repo_path: resolved.to_string_lossy().to_string(),
        db_path: db_path.to_string_lossy().to_string(),
        files_scanned: digests.len(),
        files_updated: updated,
        symbols_extracted: total_symbols,
        tombstones_removed: tombstones.len(),
        elapsed_ms: (t0.elapsed().as_secs_f64() * 1000.0 * 10.0).round() / 10.0,
    })
}

pub fn search_fts(
    db_path: &Path,
    query: &str,
    limit: usize,
) -> Result<Vec<SearchHit>, Box<dyn std::error::Error>> {
    let conn = Connection::open(db_path)?;
    init_wal_db(&conn)?;
    let safe_query = query
        .split_whitespace()
        .map(|tok| format!("\"{}\"", tok.replace('"', "")))
        .collect::<Vec<_>>()
        .join(" OR ");
    if safe_query.is_empty() {
        return Ok(Vec::new());
    }
    let mut stmt = conn.prepare(
        "SELECT file_path, bm25(rust_fts) AS r, snippet(rust_fts, 1, '[', ']', '...', 18)
         FROM rust_fts WHERE rust_fts MATCH ?1 ORDER BY r LIMIT ?2",
    )?;
    let rows = stmt.query_map(params![safe_query, limit as i64], |r| {
        Ok(SearchHit {
            file_path: r.get(0)?,
            rank: r.get(1)?,
            snippet: r.get(2)?,
        })
    })?;
    let mut hits = Vec::new();
    for row in rows {
        hits.push(row?);
    }
    Ok(hits)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_scan_treesitter_fts_and_tombstone() {
        let tmp = std::env::temp_dir().join("graphrag_rust_core_ts_test");
        let _ = fs::remove_dir_all(&tmp);
        fs::create_dir_all(&tmp).unwrap();
        let f1 = tmp.join("main.py");
        fs::write(&f1, b"class AuthService:\n    pass\ndef verify_token():\n    return True\n").unwrap();
        let db = tmp.join("core.db");

        let r1 = scan_repository(&tmp, &db).unwrap();
        assert_eq!(r1.files_scanned, 1);
        assert_eq!(r1.files_updated, 1);
        assert!(r1.symbols_extracted >= 2);

        let hits = search_fts(&db, "verify_token", 5).unwrap();
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].file_path, "main.py");

        fs::remove_file(&f1).unwrap();
        let r2 = scan_repository(&tmp, &db).unwrap();
        assert_eq!(r2.tombstones_removed, 1);
        let hits_after = search_fts(&db, "verify_token", 5).unwrap();
        assert_eq!(hits_after.len(), 0);
        let _ = fs::remove_dir_all(&tmp);
    }
}
