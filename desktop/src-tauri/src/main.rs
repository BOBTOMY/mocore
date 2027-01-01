// 墨核 MoCore 桌面壳（Tauri 2）
//
// 启动顺序：选空闲 127.0.0.1 端口 → 拉起内置 sidecar（mocore-server，PyInstaller onedir）
// → 轮询 /api/health → 把窗口从启动页导航到 http://127.0.0.1:<port>/?desktop=1
// → 退出时结束 sidecar（同时通过 stdin 管道兜底：壳崩溃时 sidecar 读到 EOF 自行退出）。
//
// 外部链接一律交给系统浏览器：on_navigation 拦截整页跳转，on_new_window 拦截 window.open / target=_blank。

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::webview::{NewWindowResponse, WebviewWindowBuilder};
use tauri::{AppHandle, Manager, RunEvent, Url, WebviewUrl, WindowEvent};
use tauri_plugin_opener::OpenerExt;

struct Sidecar(Mutex<Option<Child>>);

fn launcher_log(log_dir: &Path, message: &str) {
    let _ = fs::create_dir_all(log_dir);
    if let Ok(mut file) = OpenOptions::new()
        .create(true)
        .append(true)
        .open(log_dir.join("launcher.log"))
    {
        let _ = writeln!(file, "[{}] {}", unix_ts(), message);
    }
}

fn unix_ts() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

/// 与后端 app/core/config.py 的桌面默认目录保持一致：%APPDATA%\MoCore / Application Support/MoCore / ~/.local/share/mocore
fn resolve_data_dir(app: &AppHandle) -> PathBuf {
    if let Ok(dir) = std::env::var("MOCORE_DATA_DIR") {
        if !dir.trim().is_empty() {
            return PathBuf::from(dir);
        }
    }
    #[cfg(target_os = "windows")]
    {
        if let Ok(appdata) = std::env::var("APPDATA") {
            if !appdata.trim().is_empty() {
                return PathBuf::from(appdata).join("MoCore");
            }
        }
    }
    #[cfg(target_os = "macos")]
    {
        if let Ok(home) = std::env::var("HOME") {
            return PathBuf::from(home)
                .join("Library")
                .join("Application Support")
                .join("MoCore");
        }
    }
    if let Ok(xdg) = std::env::var("XDG_DATA_HOME") {
        if !xdg.trim().is_empty() {
            return PathBuf::from(xdg).join("mocore");
        }
    }
    if let Ok(home) = std::env::var("HOME") {
        return PathBuf::from(home).join(".local").join("share").join("mocore");
    }
    app.path()
        .app_data_dir()
        .unwrap_or_else(|_| PathBuf::from("MoCore"))
}

fn sidecar_exe_name() -> &'static str {
    if cfg!(windows) {
        "mocore-server.exe"
    } else {
        "mocore-server"
    }
}

/// 依次查找：环境变量指定 → 安装包资源目录 → 可执行文件旁 → 开发目录 src-tauri/binaries/。
fn resolve_sidecar(app: &AppHandle) -> Option<PathBuf> {
    let exe_name = sidecar_exe_name();

    if let Ok(custom) = std::env::var("MOCORE_SIDECAR_PATH") {
        let path = PathBuf::from(custom);
        if path.is_file() {
            return Some(path);
        }
    }

    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Ok(resource_dir) = app.path().resource_dir() {
        candidates.push(resource_dir.join("binaries").join("mocore-server").join(exe_name));
        candidates.push(
            resource_dir
                .join("resources")
                .join("binaries")
                .join("mocore-server")
                .join(exe_name),
        );
        candidates.push(resource_dir.join("mocore-server").join(exe_name));
        candidates.push(resource_dir.join(exe_name));
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            candidates.push(dir.join("binaries").join("mocore-server").join(exe_name));
            candidates.push(dir.join("mocore-server").join(exe_name));
        }
    }
    candidates.push(
        PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("binaries")
            .join("mocore-server")
            .join(exe_name),
    );

    candidates.into_iter().find(|path| path.is_file())
}

fn free_port() -> Result<u16, String> {
    let listener =
        TcpListener::bind(("127.0.0.1", 0)).map_err(|e| format!("无法分配本地端口：{e}"))?;
    listener
        .local_addr()
        .map(|addr| addr.port())
        .map_err(|e| format!("无法读取本地端口：{e}"))
}

/// 用最原始的 HTTP 请求探活，不引入额外 HTTP 依赖。
fn health_ok(port: u16) -> bool {
    if port == 0 {
        return false;
    }
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(300)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(800)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
    if stream
        .write_all(
            b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n",
        )
        .is_err()
    {
        return false;
    }
    let mut buffer = [0u8; 128];
    match stream.read(&mut buffer) {
        Ok(n) => {
            let head = String::from_utf8_lossy(&buffer[..n]);
            head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200")
        }
        Err(_) => false,
    }
}

fn sidecar_exited(app: &AppHandle) -> bool {
    if let Some(state) = app.try_state::<Sidecar>() {
        if let Ok(mut guard) = state.0.lock() {
            if let Some(child) = guard.as_mut() {
                if let Ok(Some(_)) = child.try_wait() {
                    return true;
                }
            }
        }
    }
    false
}

fn shutdown_sidecar(app: &AppHandle) {
    if let Some(state) = app.try_state::<Sidecar>() {
        if let Ok(mut guard) = state.0.lock() {
            if let Some(mut child) = guard.take() {
                // 先关闭 stdin 管道，让 sidecar 自己优雅退出（WAL checkpoint、刷新日志），最多等 3 秒再强杀
                drop(child.stdin.take());
                let deadline = Instant::now() + Duration::from_secs(3);
                loop {
                    match child.try_wait() {
                        Ok(Some(_)) => break,
                        _ => {
                            if Instant::now() >= deadline {
                                let _ = child.kill();
                                let _ = child.wait();
                                break;
                            }
                            std::thread::sleep(Duration::from_millis(80));
                        }
                    }
                }
            }
        }
    }
}

fn spawn_sidecar(
    app: &AppHandle,
    version: &str,
    data_dir: &Path,
    log_dir: &Path,
) -> Result<(u16, Child, PathBuf), String> {
    let sidecar = resolve_sidecar(app)
        .ok_or_else(|| "未找到内置服务程序（mocore-server），请重新安装墨核 MoCore。".to_string())?;
    let port = free_port()?;

    let mut command = Command::new(&sidecar);
    command
        .env("MOCORE_DESKTOP", "1")
        .env("MOCORE_HOST", "127.0.0.1")
        .env("MOCORE_PORT", port.to_string())
        .env("MOCORE_DATA_DIR", data_dir)
        .env("MOCORE_LOG_DIR", log_dir)
        .env("MOCORE_VERSION", version)
        .env("MOCORE_PARENT_PIPE", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    if let Some(dir) = sidecar.parent() {
        command.current_dir(dir);
    }
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let child = command
        .spawn()
        .map_err(|e| format!("无法启动内置服务（{}）：{e}", sidecar.display()))?;
    Ok((port, child, sidecar))
}

fn is_internal_url(url: &Url, port: u16) -> bool {
    match url.scheme() {
        "tauri" | "about" | "data" | "blob" => true,
        "http" | "https" => {
            let host = url.host_str().unwrap_or("");
            if host.eq_ignore_ascii_case("tauri.localhost")
                || host.eq_ignore_ascii_case("asset.localhost")
                || host.eq_ignore_ascii_case("localhost.tauri.localhost")
            {
                return true;
            }
            let is_loopback = host == "127.0.0.1" || host.eq_ignore_ascii_case("localhost");
            is_loopback && port != 0 && url.port() == Some(port)
        }
        _ => false,
    }
}

fn main() {
    let app = tauri::Builder::default()
        // 单实例：第二次双击图标时把已开的窗口提到前台
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_opener::init())
        .manage(Sidecar(Mutex::new(None)))
        .setup(|app| {
            let handle = app.handle().clone();
            let data_dir = resolve_data_dir(&handle);
            let log_dir = data_dir.join("logs");
            let _ = fs::create_dir_all(&log_dir);
            let version = app.package_info().version.to_string();

            launcher_log(
                &log_dir,
                &format!(
                    "launcher start version={version} data_dir={}",
                    data_dir.display()
                ),
            );

            let mut spawn_error: Option<String> = None;
            let port: u16;
            match spawn_sidecar(&handle, &version, &data_dir, &log_dir) {
                Ok((p, child, path)) => {
                    port = p;
                    launcher_log(
                        &log_dir,
                        &format!("sidecar spawned pid={} port={} path={}", child.id(), port, path.display()),
                    );
                    if let Ok(mut guard) = handle.state::<Sidecar>().0.lock() {
                        *guard = Some(child);
                    }
                }
                Err(err) => {
                    port = 0;
                    launcher_log(&log_dir, &format!("sidecar spawn failed: {err}"));
                    spawn_error = Some(err);
                }
            }

            let nav_handle = handle.clone();
            let new_window_handle = handle.clone();
            let window = WebviewWindowBuilder::new(
                &handle,
                "main",
                WebviewUrl::App("desktop-loading.html".into()),
            )
            .title("墨核 MoCore")
            .inner_size(1280.0, 860.0)
            .min_inner_size(980.0, 660.0)
            .center()
            .on_navigation(move |url| {
                if is_internal_url(url, port) {
                    return true;
                }
                // 其余 http(s) 链接交给系统浏览器，不在应用内打开
                if url.scheme() == "http" || url.scheme() == "https" {
                    let _ = nav_handle
                        .opener()
                        .open_url(url.as_str(), None::<&str>);
                }
                false
            })
            .on_new_window(move |url, _features| {
                if url.scheme() == "http" || url.scheme() == "https" {
                    let _ = new_window_handle
                        .opener()
                        .open_url(url.as_str(), None::<&str>);
                }
                NewWindowResponse::Deny
            })
            .build()
            .map_err(|e| std::io::Error::other(format!("无法创建主窗口：{e}")))?;

            let close_handle = handle.clone();
            window.on_window_event(move |event| {
                if let WindowEvent::Destroyed = event {
                    shutdown_sidecar(&close_handle);
                }
            });

            if let Some(err) = spawn_error {
                // 等启动页加载完成后再把失败原因画到页面上
                let error_handle = handle.clone();
                let error_log_dir = log_dir.clone();
                std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_millis(800));
                    let main_handle = error_handle.clone();
                    let message = format!(
                        "{err}\n日志：{}",
                        error_log_dir.join("server.log").display()
                    );
                    let _ = error_handle.run_on_main_thread(move || {
                        if let Some(win) = main_handle.get_webview_window("main") {
                            let quoted = serde_json::to_string(&message)
                                .unwrap_or_else(|_| "\"服务启动失败\"".to_string());
                            let _ = win.eval(&format!(
                                "window.__mocoreFail && window.__mocoreFail({quoted})"
                            ));
                        }
                    });
                });
            } else {
                let wait_handle = handle.clone();
                let wait_log_dir = log_dir.clone();
                std::thread::spawn(move || {
                    let deadline = Instant::now() + Duration::from_secs(40);
                    let mut ok = false;
                    while Instant::now() < deadline {
                        if health_ok(port) {
                            ok = true;
                            break;
                        }
                        if sidecar_exited(&wait_handle) {
                            break;
                        }
                        std::thread::sleep(Duration::from_millis(200));
                    }

                    launcher_log(
                        &wait_log_dir,
                        &format!("health check finished ok={ok} port={port}"),
                    );

                    let main_handle = wait_handle.clone();
                    let error_message = if ok {
                        None
                    } else {
                        Some(format!(
                            "墨核本地服务未能在预期时间内启动。\n请查看日志：{}",
                            wait_log_dir.join("server.log").display()
                        ))
                    };
                    let _ = wait_handle.run_on_main_thread(move || {
                        let Some(win) = main_handle.get_webview_window("main") else {
                            return;
                        };
                        if let Some(message) = error_message {
                            let quoted = serde_json::to_string(&message)
                                .unwrap_or_else(|_| "\"服务启动失败\"".to_string());
                            let _ = win.eval(&format!(
                                "window.__mocoreFail && window.__mocoreFail({quoted})"
                            ));
                        } else {
                            match Url::parse(&format!("http://127.0.0.1:{port}/?desktop=1")) {
                                Ok(url) => {
                                    let _ = win.navigate(url);
                                    let _ = win.show();
                                    let _ = win.set_focus();
                                }
                                Err(e) => {
                                    let _ = win.eval(&format!(
                                        "window.__mocoreFail && window.__mocoreFail({})",
                                        serde_json::to_string(&format!("地址无效：{e}"))
                                            .unwrap_or_else(|_| "\"地址无效\"".to_string())
                                    ));
                                }
                            }
                        }
                    });
                });
            }

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to build MoCore desktop application");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            shutdown_sidecar(app_handle);
        }
    });
}
