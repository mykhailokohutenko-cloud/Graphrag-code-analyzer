#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};
use tauri::{Manager, RunEvent, WebviewWindow};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

#[tauri::command]
fn win_minimize(window: WebviewWindow) {
    let _ = window.minimize();
}

#[tauri::command]
fn win_toggle_max(window: WebviewWindow) {
    if window.is_maximized().unwrap_or(false) {
        let _ = window.unmaximize();
    } else {
        let _ = window.maximize();
    }
}

#[tauri::command]
fn win_close(window: WebviewWindow) {
    let _ = window.close();
}

fn find_free_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .and_then(|listener| listener.local_addr())
        .map(|addr| addr.port())
        .unwrap_or(18010)
}

fn wait_for_health(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    let addr = format!("127.0.0.1:{port}");
    while Instant::now() < deadline {
        if let Ok(mut stream) = TcpStream::connect(&addr) {
            let _ = stream.set_read_timeout(Some(Duration::from_millis(800)));
            let req = format!(
                "GET /api/health HTTP/1.1\r\nHost: {addr}\r\nConnection: close\r\n\r\n"
            );
            if stream.write_all(req.as_bytes()).is_ok() {
                let mut buf = [0u8; 256];
                if let Ok(n) = stream.read(&mut buf) {
                    let head = String::from_utf8_lossy(&buf[..n]);
                    if head.contains("200 OK") {
                        return true;
                    }
                }
            }
        }
        thread::sleep(Duration::from_millis(200));
    }
    false
}

fn main() {
    let child_slot: Arc<Mutex<Option<CommandChild>>> = Arc::new(Mutex::new(None));
    let child_for_setup = Arc::clone(&child_slot);
    let child_for_exit = Arc::clone(&child_slot);

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .invoke_handler(tauri::generate_handler![win_minimize, win_toggle_max, win_close])
        .setup(move |app| {
            let port = find_free_port();
            let port_str = port.to_string();
            let sidecar = app
                .shell()
                .sidecar("graphrag-server")?
                .args(["--host", "127.0.0.1", "--port", &port_str]);
            let (mut rx, child) = sidecar.spawn()?;
            if let Ok(mut guard) = child_for_setup.lock() {
                *guard = Some(child);
            }

            let last_err: Arc<Mutex<Option<String>>> = Arc::new(Mutex::new(None));
            let err_for_rx = Arc::clone(&last_err);
            let exited_early = Arc::new(Mutex::new(false));
            let exited_for_rx = Arc::clone(&exited_early);
            tauri::async_runtime::spawn(async move {
                while let Some(event) = rx.recv().await {
                    match event {
                        CommandEvent::Stderr(line) => {
                            let msg = String::from_utf8_lossy(&line).trim().to_string();
                            if !msg.is_empty() {
                                if let Ok(mut g) = err_for_rx.lock() {
                                    *g = Some(msg);
                                }
                            }
                        }
                        CommandEvent::Terminated(payload) => {
                            if let Ok(mut g) = exited_for_rx.lock() {
                                *g = true;
                            }
                            if let Some(code) = payload.code {
                                if code != 0 {
                                    if let Ok(mut g) = err_for_rx.lock() {
                                        if g.is_none() {
                                            *g = Some(format!("exit code {code}"));
                                        }
                                    }
                                }
                            }
                            break;
                        }
                        _ => {}
                    }
                }
            });

            let handle = app.handle().clone();
            thread::spawn(move || {
                let ready = wait_for_health(port, Duration::from_secs(90));
                if let Some(win) = handle.get_webview_window("main") {
                    if ready {
                        let _ = win.eval("window.__bootTarget=1.0;");
                        thread::sleep(Duration::from_millis(280));
                        if let Ok(url) = format!("http://127.0.0.1:{port}/desktop").parse() {
                            let _ = win.navigate(url);
                        }
                    } else {
                        let detail = last_err
                            .lock()
                            .ok()
                            .and_then(|g| g.clone())
                            .unwrap_or_else(|| "таймаут ожидания /api/health (90с)".to_string());
                        let safe_detail = detail.replace('\\', "\\\\").replace('\'', "\\'").replace('\n', " ");
                        let script = format!(
                            "var s=document.querySelector('.sub');if(s)s.textContent='Не удалось запустить локальный сервер: {safe_detail}';"
                        );
                        let _ = win.eval(&script);
                    }
                }
            });

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building GraphRAG desktop application");

    app.run(move |_app_handle, event| {
        if let RunEvent::Exit = event {
            if let Ok(mut guard) = child_for_exit.lock() {
                if let Some(child) = guard.take() {
                    let _ = child.kill();
                }
            }
        }
    });
}
