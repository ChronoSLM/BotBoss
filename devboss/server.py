from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, BackgroundTasks
from fastapi.responses import HTMLResponse
import uvicorn
from pathlib import Path
import datetime
import asyncio
from typing import List

from devboss.config import load_config, DevbossConfig
from devboss.cli import _find_cli_config_path
from devboss.orchestrator import run_task

app = FastAPI(title="Devboss Dashboard")

# --- WebSocket Broadcast State ---
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast_html(self, html_snippet: str):
        for connection in list(self.active_connections):
            try:
                await connection.send_text(html_snippet)
            except Exception:
                self.disconnect(connection)

manager = ConnectionManager()

def get_config() -> DevbossConfig:
    config_path = _find_cli_config_path()
    if config_path:
        return load_config(config_path)
    return DevbossConfig()

def get_artifacts_root(config: DevbossConfig) -> Path:
    config_path = _find_cli_config_path()
    config_base = config_path.resolve().parent if config_path else Path.cwd()
    root = Path(config.artifacts.root_dir).expanduser()
    if not root.is_absolute():
        root = config_base / root
    return root

@app.websocket("/ws/stream")
async def websocket_endpoint(websocket: WebSocket, background_tasks: BackgroundTasks):
    await manager.connect(websocket)
    try:
        while True:
            # Receive messages from the client
            data = await websocket.receive_text()
            try:
                import json
                msg = json.loads(data)
                if msg.get("chatMessage"):
                    # This is from the HTMX form
                    task_text = msg["chatMessage"]
                    config = get_config()
                    
                    # Parse the active project from the message if provided
                    project_name = msg.get("currentProject", "")
                    if project_name and config.workspace.root_dir:
                        repo = Path(config.workspace.root_dir).expanduser() / project_name
                    else:
                        repo = Path.cwd()
                        
                    background_tasks.add_task(background_run_task, task_text, repo, config)
            except json.JSONDecodeError:
                pass
    except WebSocketDisconnect:
        manager.disconnect(websocket)

@app.get("/", response_class=HTMLResponse)
def index():
    return """
    <!DOCTYPE html>
    <html lang="en" class="dark">
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>Devboss Live Dashboard</title>
            <script src="https://cdn.tailwindcss.com"></script>
            <script>
                tailwind.config = {
                    darkMode: 'class',
                    theme: {
                        extend: {
                            colors: {
                                dark: '#0b0f19',
                                card: 'rgba(30, 41, 59, 0.7)',
                                accent: '#3b82f6',
                            }
                        }
                    }
                }
            </script>
            <script src="https://unpkg.com/htmx.org@1.9.6"></script>
            <script src="https://unpkg.com/htmx.org/dist/ext/ws.js"></script>
            <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/xterm@5.3.0/css/xterm.css" />
            <script src="https://cdn.jsdelivr.net/npm/xterm@5.3.0/lib/xterm.js"></script>
            <script src="https://cdn.jsdelivr.net/npm/xterm-addon-fit@0.8.0/lib/xterm-addon-fit.js"></script>
            <style>
                body { 
                    background-color: #0b0f19;
                    background-image: radial-gradient(circle at 15% 50%, rgba(59, 130, 246, 0.15), transparent 25%),
                                      radial-gradient(circle at 85% 30%, rgba(139, 92, 246, 0.15), transparent 25%);
                    color: #e2e8f0;
                    font-family: 'Inter', system-ui, sans-serif;
                }
                .glass-card {
                    background: rgba(30, 41, 59, 0.7);
                    backdrop-filter: blur(12px);
                    -webkit-backdrop-filter: blur(12px);
                    border: 1px solid rgba(255, 255, 255, 0.05);
                    box-shadow: 0 10px 30px -10px rgba(0, 0, 0, 0.5);
                }
                .stream-logs {
                    font-family: 'JetBrains Mono', 'Fira Code', monospace;
                    font-size: 0.875rem;
                }
                .log-line {
                    padding: 0.5rem;
                    border-bottom: 1px solid rgba(255,255,255,0.05);
                    animation: fadeIn 0.3s ease-out;
                }
                @keyframes fadeIn {
                    from { opacity: 0; transform: translateY(5px); }
                    to { opacity: 1; transform: translateY(0); }
                }
                /* Custom Scrollbar */
                ::-webkit-scrollbar { width: 8px; height: 8px; }
                ::-webkit-scrollbar-track { background: rgba(0,0,0,0.2); border-radius: 4px; }
                ::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.1); border-radius: 4px; }
                ::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.2); }
            </style>
        </head>
        <body hx-ext="ws" ws-connect="/ws/stream" class="min-h-screen text-slate-200 p-4 md:p-8">
            <div class="max-w-7xl mx-auto space-y-6">
                <!-- Header -->
                <header class="flex items-center justify-between glass-card rounded-2xl p-6">
                    <div class="flex items-center space-x-4">
                        <div class="h-12 w-12 rounded-xl bg-gradient-to-br from-blue-500 to-indigo-600 flex items-center justify-center shadow-lg shadow-blue-500/30">
                            <svg class="w-6 h-6 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 10V3L4 14h7v7l9-11h-7z"></path></svg>
                        </div>
                        <div>
                            <h1 class="text-2xl font-bold text-white tracking-tight">Devboss</h1>
                            <p class="text-slate-400 text-sm">Live Agent Dashboard</p>
                        </div>
                    </div>
                    <div class="flex items-center space-x-2">
                        <span class="relative flex h-3 w-3">
                            <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-green-400 opacity-75"></span>
                            <span class="relative inline-flex rounded-full h-3 w-3 bg-green-500"></span>
                        </span>
                        <span class="text-sm text-slate-300 font-medium">System Online</span>
                    </div>
                </header>
                
                <div class="grid grid-cols-1 lg:grid-cols-4 gap-6">
                    <!-- Sidebar: Projects & History -->
                    <div class="space-y-6 lg:col-span-1">
                        <div class="glass-card rounded-2xl p-5">
                            <h2 class="text-lg font-semibold text-white mb-4 flex items-center">
                                <svg class="w-5 h-5 mr-2 text-blue-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z"></path></svg>
                                Workspace
                            </h2>
                            <div hx-get="/api/projects/html" hx-trigger="load, every 10s" class="space-y-2">
                                <div class="animate-pulse flex space-x-4">
                                    <div class="flex-1 space-y-3 py-1">
                                        <div class="h-2 bg-slate-700 rounded w-3/4"></div>
                                        <div class="h-2 bg-slate-700 rounded w-1/2"></div>
                                    </div>
                                </div>
                            </div>
                        </div>

                        <div class="glass-card rounded-2xl p-5">
                            <h2 class="text-lg font-semibold text-white mb-4 flex items-center">
                                <svg class="w-5 h-5 mr-2 text-indigo-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z"></path></svg>
                                Run History
                            </h2>
                            <div hx-get="/api/reports/html" hx-trigger="load, every 10s" class="space-y-2 max-h-[300px] overflow-y-auto pr-2">
                                <div class="text-sm text-slate-400">Loading history...</div>
                            </div>
                        </div>
                    </div>

                    <!-- Main Content: Streams & Terminal -->
                    <div class="lg:col-span-3 space-y-6">
                        <!-- Orchestrator Form -->
                        <div class="glass-card rounded-2xl p-5">
                            <form ws-send id="chat-form" class="flex flex-col sm:flex-row gap-3">
                                <input type="text" id="currentProject" name="currentProject" placeholder="Project name..." 
                                    class="bg-slate-900/50 border border-slate-700 text-white text-sm rounded-lg focus:ring-blue-500 focus:border-blue-500 block w-full sm:w-48 p-3 placeholder-slate-500 transition-colors">
                                <div class="relative flex-1">
                                    <input type="text" name="chatMessage" placeholder="Es: Crea un login form con React e Tailwind..." required autocomplete="off"
                                        class="bg-slate-900/50 border border-slate-700 text-white text-sm rounded-lg focus:ring-blue-500 focus:border-blue-500 block w-full p-3 pl-4 pr-12 placeholder-slate-500 transition-colors">
                                    <button type="submit" class="absolute right-2 top-1/2 -translate-y-1/2 p-2 bg-blue-600 hover:bg-blue-500 text-white rounded-md transition-colors">
                                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M14 5l7 7m0 0l-7 7m7-7H3"></path></svg>
                                    </button>
                                </div>
                            </form>
                            <p class="mt-3 text-xs text-slate-500 italic">Lascia vuoto il nome progetto per usare la cartella corrente, o inventane uno per fare scaffolding.</p>
                        </div>

                        <!-- Grid for Activity and Terminal -->
                        <div class="grid grid-cols-1 xl:grid-cols-2 gap-6">
                            <!-- Activity Stream -->
                            <div class="glass-card rounded-2xl p-5 flex flex-col h-[500px]">
                                <h2 class="text-lg font-semibold text-white mb-4 flex items-center">
                                    <svg class="w-5 h-5 mr-2 text-green-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z"></path></svg>
                                    Agent Thoughts
                                </h2>
                                <div id="stream-container" class="flex-1 bg-[#0b0f19] rounded-xl border border-slate-800 p-4 overflow-y-auto stream-logs shadow-inner relative">
                                    <div class="sticky top-0 w-full h-8 bg-gradient-to-b from-[#0b0f19] to-transparent pointer-events-none"></div>
                                    <div id="stream-logs" class="space-y-1 pb-4"></div>
                                </div>
                            </div>

                            <!-- Terminal -->
                            <div class="glass-card rounded-2xl p-5 flex flex-col h-[500px]">
                                <h2 class="text-lg font-semibold text-white mb-4 flex items-center">
                                    <svg class="w-5 h-5 mr-2 text-orange-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 9l3 3-3 3m5 0h3M5 20h14a2 2 0 002-2V6a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z"></path></svg>
                                    Live Terminal
                                </h2>
                                <div class="flex-1 bg-black rounded-xl border border-slate-800 p-3 overflow-hidden shadow-inner flex flex-col">
                                    <div id="terminal-container" class="w-full h-full"></div>
                                </div>
                            </div>
                        </div>

                        <!-- Report Details Panel -->
                        <div class="glass-card rounded-2xl p-6" id="report-view">
                            <h2 class="text-lg font-semibold text-white mb-4">Report Details</h2>
                            <div class="flex flex-col items-center justify-center h-32 border-2 border-dashed border-slate-700 rounded-xl text-slate-500">
                                <svg class="w-8 h-8 mb-2" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"></path></svg>
                                Seleziona un report dallo storico per visualizzarlo qui.
                            </div>
                        </div>
                    </div>
                </div>
            </div>
            
            <script>
                // XTerm Setup
                var term = new Terminal({
                    theme: { background: '#000' },
                    fontFamily: 'monospace',
                    fontSize: 14
                });
                var fitAddon = new FitAddon.FitAddon();
                term.loadAddon(fitAddon);
                term.open(document.getElementById('terminal-container'));
                fitAddon.fit();
                
                // Resize terminal on window resize
                window.addEventListener('resize', () => { fitAddon.fit(); });
                
                // Intercept WS messages for terminal
                document.body.addEventListener('htmx:wsBeforeMessage', function(e) {
                    if (e.detail.message.startsWith('{"type":"terminal"')) {
                        try {
                            let data = JSON.parse(e.detail.message);
                            term.write(data.content);
                            e.preventDefault(); // Stop HTMX from parsing
                        } catch (err) { console.error(err); }
                    }
                });

                function selectProject(name) {
                    var el = document.getElementById('currentProject');
                    if (el) {
                        el.value = name;
                        el.classList.add('ring-2', 'ring-blue-500');
                        setTimeout(() => el.classList.remove('ring-2', 'ring-blue-500'), 500);
                    }
                }
                
                document.body.addEventListener('htmx:wsAfterMessage', function(e) {
                    // Smooth auto-scroll for logs
                    var logs = document.getElementById('stream-container');
                    if(logs) {
                        logs.scrollTo({ top: logs.scrollHeight, behavior: 'smooth' });
                    }
                });
                
                // Keep terminal fitted
                new ResizeObserver(() => fitAddon.fit()).observe(document.getElementById('terminal-container'));
                document.body.addEventListener('htmx:wsAfterSend', function(e) {
                    document.getElementById('chat-form').reset();
                    term.clear();
                });
            </script>
        </body>
    </html>
    """

@app.get("/api/projects/html", response_class=HTMLResponse)
def api_projects_html():
    config = get_config()
    if not config.workspace.root_dir:
        return "<i>Workspace root_dir not configured.</i>"
        
    root = Path(config.workspace.root_dir).expanduser()
    if not root.exists():
        return "<i>Workspace directory not found.</i>"
        
    projects = []
    for item in root.iterdir():
        if item.is_dir() and not item.name.startswith(".") and item.name not in config.workspace.ignore_dirs:
            # We assume a valid project might have a .git folder or is just a subfolder
            projects.append(item.name)
            
    if not projects:
        return "<i>No projects found.</i>"
        
    html = "<div class='space-y-2'>"
    for p in sorted(projects):
        html += f"""
        <div onclick=\"selectProject('{p}')\" title='Click to select' 
             class='flex items-center p-3 rounded-xl bg-slate-800/50 hover:bg-blue-900/30 border border-slate-700 hover:border-blue-500/50 cursor-pointer transition-all group'>
            <svg class='w-5 h-5 text-slate-400 group-hover:text-blue-400 mr-3' fill='none' stroke='currentColor' viewBox='0 0 24 24'><path stroke-linecap='round' stroke-linejoin='round' stroke-width='2' d='M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z'></path></svg>
            <span class='text-sm font-medium text-slate-300 group-hover:text-white'>{p}</span>
        </div>"""
    html += "</div>"
    return html

@app.get("/api/reports/html", response_class=HTMLResponse)
def api_reports_html():
    config = get_config()
    artifacts_root = get_artifacts_root(config)
    
    if not artifacts_root.exists():
        return "<i>No reports found.</i>"

    reports = []
    for repo_dir in artifacts_root.iterdir():
        if repo_dir.is_dir():
            for run_dir in repo_dir.iterdir():
                report_file = run_dir / "report.md"
                if report_file.exists():
                    stat = report_file.stat()
                    reports.append({
                        "repo": repo_dir.name,
                        "run_id": run_dir.name,
                        "timestamp": datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
                    })
    
    reports.sort(key=lambda x: x["timestamp"], reverse=True)
    
    if not reports:
         return "<i>No reports found.</i>"

    html = "<div class='space-y-3'>"
    for r in reports:
        html += f"""
        <div hx-get='/api/reports/{r['repo']}/{r['run_id']}' hx-target='#report-view' 
             class='p-3 rounded-xl bg-slate-800/50 hover:bg-indigo-900/30 border border-slate-700 hover:border-indigo-500/50 cursor-pointer transition-all group'>
            <div class='flex justify-between items-center mb-1'>
                <span class='text-sm font-semibold text-white group-hover:text-indigo-300'>{r['repo']}</span>
                <span class='text-xs text-slate-500'>{r['timestamp']}</span>
            </div>
            <div class='text-xs text-slate-400 truncate'>{r['run_id']}</div>
        </div>"""
    html += "</div>"
    return html

@app.get("/api/reports/{repo}/{run_id}", response_class=HTMLResponse)
def api_report_content(repo: str, run_id: str):
    config = get_config()
    artifacts_root = get_artifacts_root(config)
    report_file = artifacts_root / repo / run_id / "report.md"
    if report_file.exists():
        import html
        content = html.escape(report_file.read_text(encoding="utf-8"))
        return f"""
        <h2 class='text-lg font-semibold text-white mb-4'>Report: {run_id}</h2>
        <div class='bg-slate-900 rounded-xl border border-slate-700 p-4 overflow-x-auto'>
            <pre class='text-sm text-slate-300 font-mono'>{content}</pre>
        </div>"""
    return "<i class='text-slate-500'>Report not found</i>"

# --- Async Background Task Wrapper ---
def background_run_task(task_desc: str, repo: Path, config: DevbossConfig):
    loop = asyncio.new_event_loop()
    
    def emit_progress(msg: str):
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        html_msg = f'<div id="stream-logs" hx-swap-oob="beforeend"><div class="log-line text-slate-300"><span class="text-slate-500">[{timestamp}]</span> {msg}</div></div>'
        
        # Invia il messaggio al websocket (non blocca se c'è un event loop attivo altrove, ma qui usiamo run_coroutine_threadsafe se c'è un loop)
        try:
            main_loop = asyncio.get_running_loop()
            asyncio.run_coroutine_threadsafe(manager.broadcast_html(html_msg), main_loop)
        except RuntimeError:
            pass # No running loop to broadcast to (e.g. running outside ASGI)

    def stream_terminal(chunk: str):
        import json
        msg = json.dumps({"type": "terminal", "content": chunk})
        try:
            main_loop = asyncio.get_running_loop()
            asyncio.run_coroutine_threadsafe(manager.broadcast_html(msg), main_loop)
        except RuntimeError:
            pass

    run_task(
        task_desc=task_desc,
        repo=repo,
        config=config,
        progress_callback=emit_progress,
        terminal_callback=stream_terminal
    )


# --- Webhooks ---
@app.post("/api/telegram/webhook")
async def telegram_webhook(request: Request, background_tasks: BackgroundTasks):
    config = get_config()
    if not config.telegram.enabled or not config.telegram.webhook_url:
        return {"status": "ignored"}
    
    update_data = await request.json()
    
    # We will instantiate the Telegram bot in processing mode
    from devboss.tools.telegram_bot import DevbossTelegramBot
    bot = DevbossTelegramBot(config)
    
    # Process update synchronously in the background task to avoid blocking the API
    background_tasks.add_task(bot.process_update, update_data)
    
    return {"status": "ok"}

@app.post("/api/github/webhook")
async def github_webhook(request: Request, background_tasks: BackgroundTasks):
    config = get_config()
    if not config.github.enabled or not config.github.webhook_secret:
        return {"status": "ignored"}
        
    # TODO: Implement GitHub signature verification and PR logic in devboss.tools.github
    from devboss.tools.github import process_github_webhook
    
    payload = await request.body()
    signature = request.headers.get("X-Hub-Signature-256")
    event = request.headers.get("X-GitHub-Event")
    
    background_tasks.add_task(process_github_webhook, config, event, signature, payload)
    
    return {"status": "accepted"}

def run_server(host: str = "127.0.0.1", port: int = 8000):
    uvicorn.run(app, host=host, port=port)
