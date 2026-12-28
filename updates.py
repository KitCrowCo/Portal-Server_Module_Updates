"""updates.py - this portal's code against its git servers, as pages: bring it up to date, send it, export it; add repositories from what a server really has; see which keys still work.
How it is done is Git Manager's (its git_sync service, by data/_tools/git_manager/sync.json); nothing here runs git or keeps settings of its own. Reached at /module/updates/.
Only what a person asks for is asked of a server: opening a page contacts none, except Add a repository (one list) and Keys (one question per key)."""
import re, json, time, asyncio, traceback
from pathlib import Path
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse, FileResponse

MODULE_META = {"label": "Updates", "icon": "&#x21C5;", "description": "This portal's code against its git servers: bring up to date, send, add repositories", "access": ["admin"]}
router = APIRouter()
ENV, _P = {}, "/module/updates"
UI = IM = None

def init_module(env: dict):
    global UI, IM
    ENV.update(env)
    UI = env["templates"].env.globals.get("UI")
    env["tools"]["built_ins"].json_rules("git_sync", lambda: _gs()["json_rules"]())
    IM = env["InterfaceManager"](nesting_level=1, db_path=f"""{env["data_dir"]}/im_registry.db""")

def _gs(): return ENV["services"]["git_sync"]   # Git Manager is a tool, so it is loaded before this module
def _is_admin(request) -> bool: return getattr(request.state.user, "role", "") == "admin"

# --- The frame every screen is in ---

SCREENS = (("sync", "Pull and push"), ("add", "Add a repository"), ("lists", "Folders by target"), ("keys", "Keys"), ("json", "JSON"))

def _page(what: str, body: str, note: str = "", ok: bool = True) -> str:
    tabs = "".join(f"""<button type="button" class="ui-btn" hx-get="{_P}/show?what={k}" hx-target="#up-sync" hx-swap="outerHTML" hx-indicator="#up-wait" style="{"border-color:var(--accent);background:var(--accent_dim)" if k == what else ""}">{label}</button>""" for k, label in SCREENS)
    return f"""<div id="up-sync" class="glass" style="padding:.8rem;display:flex;flex-direction:column;gap:.5rem"><div class="row" style="flex-wrap:wrap">{tabs}<span id="up-wait" class="htmx-indicator status-label">asking the server ...</span></div>{f'<div class="{"status-label" if ok else "err-box"}">{UI.escape(note)}</div>' if note else ""}{body}</div>"""

# --- Bring up to date, send, export ---


def _sync_rows(rs: dict, results: dict, push: dict, pull: dict) -> str:
    covers = lambda p: "push and pull" if p in push and p in pull else "push only" if p in push else "pull only" if p in pull else "neither"
    return "".join(f"""<tr><td><input type="checkbox" name="paths" value="{UI.escape(p)}" title="Include this folder - with none ticked, Check / Pull / Push act on every folder that direction covers"></td><td class="mono" style="font-size:.75rem">{UI.escape(p)}</td><td class="status-label">{UI.escape(r)}</td><td class="status-label">{covers(p)}</td><td class="status-label">{UI.escape(results.get(p, ""))}</td></tr>""" for p, r in rs.items())

def _sync_chips(rs: dict) -> str:
    groups = sorted({p.split("/")[0] if p.count("/") < 3 else "/".join(p.split("/")[:3]) for p in rs})
    pick = lambda g: f"""<button type="button" class="chip" onclick="this.closest('form').querySelectorAll('input[name=paths]').forEach(c=>{{if(c.value==='{g}'||c.value.startsWith('{g}/'))c.checked=!c.checked}})">{UI.escape(g)}</button>"""
    return "".join(pick(g) for g in groups) + """<button type="button" class="chip" onclick="this.closest('form').querySelectorAll('input[name=paths]').forEach(c=>c.checked=false)">none</button>"""

def _sync_page(request: Request, target: str = "", out: dict = None, note: str = "", ok: bool = True) -> str:
    """The first screen: pick a target, tick folders (none = all), Check / Pull / Push. What each does is the target's rules in the config (shown in the bar)."""
    gs, c = _gs(), _gs()["config"]()
    names = [n for n in gs["targets"](c) if gs["may_use"](c, n, request.state.user)]
    if not names: return _page("sync", f"""<div class="status-label">No target yet that you may use. {"Make one under Add a repository." if _is_admin(request) else "An admin makes targets, and lists who may use each."}</div>""")
    target = target if target in names else names[0]
    t, inst, last = c["targets"][target], gs["instance"](c), gs["last"]()
    results = (out or {}).get("results") or (last.get("results", {}) if last.get("target") == target else {})
    after = "".join(f"""<div class="status-label">{UI.escape(a)}</div>""" for a in (out or {}).get("after", []))
    rules = f"""push {t.get("push", "force")} &#xB7; pull {t.get("pull", "replace")} &#xB7; history {t.get("history", "keep")} &#xB7; {UI.escape(t["owner"])} / {UI.escape(t.get("branch", "main"))}{" &#xB7; after push: " + UI.escape(", ".join(h["service"] + "." + h["call"] for h in t.get("after_push", []))) if t.get("after_push") else ""}{" &#xB7; after pull: " + UI.escape(", ".join(h["service"] + "." + h["call"] + (" " + str(h.get("args", {}).get("setup", "")) if h.get("args") else "") for h in t.get("after_pull", []))) if t.get("after_pull") else ""}"""
    opts = "".join(f"""<option value="{UI.escape(n)}"{" selected" if n == target else ""}>{UI.escape(n)}</option>""" for n in names)
    rs, push, pull = gs["repos"](c, target), gs["repos"](c, target, "push"), gs["repos"](c, target, "pull")
    listed = "".join(f"""<div class="status-label">{UI.escape(x)}</div>""" for x in gs["explain"](c, target))
    return _page("sync", f"""<div class="row"><b class="grow">{UI.escape(inst["name"])} ({UI.escape(inst["role"])})</b><span class="status-label">{"last: " + UI.escape(last.get("op", "") + " " + last.get("target", "") + " " + last.get("at", "").replace("T", " ") + " by " + last.get("user", "")) if last else ""}</span></div>
                   {_sync_mine_html(request, target)}
                   <form class="sync-run" hx-post="{_P}/run" hx-target="#up-sync" hx-swap="outerHTML" style="display:flex;flex-direction:column;gap:.4rem">
                       <div class="row"><label class="status-label">Target <select name="target" class="module-select" style="width:auto" hx-get="{_P}/show" hx-target="#up-sync" hx-swap="outerHTML" hx-trigger="change" hx-include="this">{opts}</select></label><span class="status-label grow">{rules}</span></div>
                       {listed}<div class="row">{_sync_chips(rs)}</div>
                       <div class="scroll-pane" style="max-height:55vh"><table class="data-table" style="width:100%"><tr><th title="Tick the folders to act on; none ticked = all">Only</th><th>Folder</th><th>Repository</th><th title="Which direction this target's list covers for the folder">Covers</th><th>Result</th></tr>{_sync_rows(rs, results, push, pull)}</table></div>
                       <input type="text" name="message" placeholder="Commit message for Push (blank = your name, this portal, date)" class="module-select">
                       {_sync_export_opts(c, target)}
                       <div class="row"><button class="ui-btn" name="op" value="status">Check</button><button class="ui-btn" name="op" value="pull" hx-confirm="Pull the ticked folders (all {len(pull)} its pull list covers when none are ticked) from {UI.escape(target)}? Rule: pull {t.get("pull", "replace")}{" - each folder becomes exactly the target's version (what is here is kept as a backup branch)" if t.get("pull", "replace") == "replace" else ""}.">&#x2193; Pull</button><button class="ui-btn" name="op" value="push" hx-confirm="Push the ticked folders (all {len(push)} its push list covers when none are ticked) to {UI.escape(target)}? Rule: push {t.get("push", "force")}{" - the target gets exactly what is here (what it had is kept here as a branch)" if t.get("push", "force") == "force" else ""}{"; history snapshot - one new commit without history" if t.get("history") == "snapshot" else ""}.">&#x2191; Push</button><button class="ui-btn" name="op" value="export" title="One zip of the ticked folders (all {len(push)} its push list covers when none are ticked) as they are here now, filtered by Export options, to download - for a reader that cannot reach the git servers. Nothing is sent anywhere.">&#x1F4E6; Export</button><span class="htmx-indicator status-label">working...</span><span class="status-label" hx-get="{_P}/progress" hx-trigger="every 1s [document.querySelector('#up-sync form.sync-run')?.classList.contains('htmx-request')]" hx-target="this" hx-swap="innerHTML"></span></div>
                       {_create_btn(target, results)}
                       {after}
                   </form>{_sync_exports_html(request)}<div hx-get="/module/dev_studio/cleanup" hx-trigger="load" hx-swap="outerHTML"></div>""", note, ok)

def _sync_mine_html(request: Request, target: str) -> str:
    """What the person acting chooses for themselves: their commit identity, and which of their own Git Manager connections (their token) this target uses when they act - the target's own when none is chosen."""
    gs, user, admin = _gs(), getattr(request.state.user, "username", ""), getattr(request.state.user, "role", "") == "admin"
    me, cfg = gs["mine"](user), gs["config"]()
    ident = me.get("identity") or cfg.get("users", {}).get(user) or {}
    chosen = (me.get("connections") or {}).get(target, "")
    own = cfg["targets"][target].get("connection_id", "")
    opts = f"""<option value="">the target's own ({UI.escape(own)})</option>""" + "".join(f"""<option value="{UI.escape(c["id"])}"{" selected" if c["id"] == chosen else ""}>{UI.escape(c["label"])} - {UI.escape(c["user"])} @ {UI.escape(c["url"][:30])}</option>""" for c in gs["connections"](user, admin) if c["owner"] == user)
    return f"""<details class="sec"><summary>You: {UI.escape(ident.get("name") or "no commit identity yet")}{" &lt;" + UI.escape(ident["email"]) + "&gt;" if ident.get("email") else ""} &#xB7; on {UI.escape(target)} as {UI.escape(chosen or "the target's connection")}</summary><form hx-post="{_P}/mine" hx-target="#up-sync" hx-swap="outerHTML" class="row" style="flex-wrap:wrap;gap:.4rem"><input type="hidden" name="target" value="{UI.escape(target)}"><input class="module-select" name="name" value="{UI.escape(ident.get("name", ""))}" placeholder="name on commits" style="width:auto"><input class="module-select" name="email" value="{UI.escape(ident.get("email", ""))}" placeholder="email on commits" style="width:auto"><label class="status-label">Connection for {UI.escape(target)} <select name="connection_id" class="module-select" style="width:auto">{opts}</select></label><button class="ui-btn">Save mine</button></form><div class="status-label">Your own connections are made on the Git Manager page (Keys, above) (your account and token on that server). A target's own identity, when its config gives one, still signs what is pushed to it.</div></details>"""

def _create_btn(target: str, results: dict) -> str:
    """After a Check or Push that found repositories missing on the target: one button that creates them there (Git Manager, through the server's API) and pushes those folders."""
    missing = [p for p, r in results.items() if r.startswith(f"missing on {target} - Create")]
    if not missing: return ""
    return f"""<div class="row" style="align-items:center"><button type="button" class="ui-btn" hx-post="{_P}/run" hx-target="#up-sync" hx-swap="outerHTML" hx-include="closest form" hx-vals='{{"op": "push", "create": "1", "only_missing": "1"}}' hx-confirm="Create {len(missing)} repositor{"y" if len(missing) == 1 else "ies"} on {UI.escape(target)} and push those folders?">Create &amp; push {len(missing)} missing</button><span class="status-label">{UI.escape(", ".join(missing))}</span></div>"""

def _sync_grid_html(c: dict) -> str:
    """Which folder goes to and comes from which target, as ticks: one row per folder any list names, a push and a pull tick per target, and per target whether folders added later come along by themselves. A folder a target cannot take (not on the list it is like, not its own) has no ticks there."""
    g = _gs()["grid"](c)
    if not g["targets"]: return ""
    ts = list(g["targets"])
    tick = lambda n, op, p: f"""<input type="checkbox" name="{UI.escape(n)}|{op}" value="{UI.escape(p)}"{" checked" if p in g["targets"][n][op] else ""} title="{op} {UI.escape(p)} {"to" if op == "push" else "from"} {UI.escape(n)}">""" if p in g["targets"][n]["can"] else ""
    head = "".join(f"""<th colspan="2" style="text-align:center">{UI.escape(n)}<br><select name="{UI.escape(n)}|white" class="module-select" style="width:auto;font-size:.7rem" title="When a folder is added to the list this target is like"><option value="1"{" selected" if g["targets"][n]["white"] else ""}>new folders stay off</option><option value=""{"" if g["targets"][n]["white"] else " selected"}>new folders come along</option></select></th>""" for n in ts)
    sub = "".join("""<th class="status-label">push</th><th class="status-label">pull</th>""" for _ in ts)
    rows = "".join(f"""<tr><td class="mono" style="font-size:.72rem">{UI.escape(p)}</td><td class="status-label">{UI.escape(r)}</td>{"".join(f"<td>{tick(n, 'push', p)}</td><td>{tick(n, 'pull', p)}</td>" for n in ts)}</tr>""" for p, r in g["folders"].items())
    return f"""<div class="status-label">What each target is sent and what is taken from it. Saving writes each target's lists as names (a pattern written by hand in a target's lists is replaced); everything else in the config stays as it is. A folder missing here is added under Add a repository.</div>
               <form hx-post="{_P}/grid" hx-target="#up-sync" hx-swap="outerHTML"><div class="scroll-pane" style="max-height:60vh"><table class="data-table"><tr><th rowspan="2">Folder</th><th rowspan="2">Repository</th>{head}</tr><tr>{sub}</tr>{rows}</table></div><div class="form-actions"><button class="ui-btn">Save these lists</button></div></form>"""

def _sync_export_opts(c: dict, target: str) -> str:
    """Export's filters for this one export, filled with what the config gives (config "export", then the target's "export"); changing them here does not change the config."""
    gs = _gs()
    r, ch = gs["export_rules"](c, target), gs["export_choices"]
    sel = lambda k, labels: f"""<select name="exp_{k}" class="module-select" style="width:auto">{"".join(_opt(v, labels[v], str(r[k]) == v) for v in ch[k])}</select>"""
    return f"""<details class="sec"><summary>Export options <span class="status-label">(for the &#x1F4E6; Export button; defaults from the config's "export" and this target's "export")</span></summary><div class="row" style="flex-wrap:wrap;gap:.4rem">
               <label class="status-label">Binary files (fonts, images, models) {sel("binary", {"skip": "left out", "keep": "kept"})}</label>
               <label class="status-label">Files larger than <input type="number" name="exp_max_kb" min="0" value="{r["max_kb"]}" class="module-select" style="width:6em"> KB left out (0 = no limit)</label>
               <label class="status-label">Top folders {sel("layout", {"repo": "by repository name", "folder": "by folder path here"})}</label>
               <label class="status-label">Form {sel("form", {"files": "the files as they are", "text": "one Markdown file per repository"})}</label>
               <label class="status-label">This target's excludes <select name="exp_target_excludes" class="module-select" style="width:auto"><option value="1"{" selected" if r["target_excludes"] else ""}>applied</option><option value="0"{"" if r["target_excludes"] else " selected"}>not applied</option></select></label></div>
               <label class="status-label">Also leave out (one name or pattern a line, matched against each path and each folder name in it; e.g. fonts, katex, *.woff2, static/js/codemirror)</label><textarea name="exp_skip" class="cm-input mono" rows="5" style="width:100%;box-sizing:border-box;font-size:.72rem">{UI.escape(chr(10).join(r["skip"]))}</textarea></details>"""

def _opt(value: str, label: str, on: bool) -> str: return f"""<option value="{UI.escape(value)}"{" selected" if on else ""}>{UI.escape(label)}</option>"""

def _export_given(form) -> dict:
    """What the Export options set for this export (the config's values when the options were left as shown)."""
    return {"binary": form.get("exp_binary"), "layout": form.get("exp_layout"), "form": form.get("exp_form"), "max_kb": int(form.get("exp_max_kb") or 0) if form.get("exp_max_kb") is not None else None, "target_excludes": form.get("exp_target_excludes") == "1" if form.get("exp_target_excludes") is not None else None, "skip": [x.strip() for x in str(form.get("exp_skip")).splitlines() if x.strip()] if form.get("exp_skip") is not None else None}

def _note_div(note: str) -> str: return f"""<div class="status-label">{UI.escape(note)}</div>""" if note else ""

def _may_export(request: Request, rec: dict) -> bool: return getattr(request.state.user, "role", "") == "admin" or rec["by"] == getattr(request.state.user, "username", "")   # an admin, or whoever made it

def _sync_exports_html(request: Request, note: str = "") -> str:
    """Exports made on this portal (yours; an admin sees all), newest first: download, or tick and remove."""
    xs = [x for x in _gs()["exports"]() if _may_export(request, x)]
    if not xs and not note: return ""
    rows = "".join(f"""<tr><td><input type="checkbox" name="files" value="{UI.escape(x["file"])}"></td><td><a class="mono" href="{_P}/export?file={UI.escape(x["file"])}" download>{UI.escape(x["file"])}</a></td><td>{UI.escape(x["target"])}</td><td>{len(x["results"])} folder(s)</td><td>{round(x["size"] / 1048576, 1)} MB</td><td>{UI.escape(x["by"])}</td><td>{UI.escape(x["at"].replace("T", " "))}</td></tr>""" for x in xs)
    return f"""<details id="up-exports" class="glass" style="padding:.6rem" open><summary><b>Exports</b> <span class="status-label">{len(xs)} kept in data/_tools/git_manager/exports</span></summary>{_note_div(note)}
               <form hx-post="{_P}/exports/remove" hx-target="#up-exports" hx-swap="outerHTML" hx-confirm="Remove the ticked exports? Each zip and its record are deleted; the folders they came from are not touched."><div class="scroll-pane" style="max-height:30vh"><table class="data-table" style="width:100%"><tr><th></th><th>file (download)</th><th>target</th><th>folders</th><th>size</th><th>by</th><th>made</th></tr>{rows}</table></div><div class="form-actions"><button class="ui-btn">Remove ticked</button></div></form></details>"""

def _lists_page(note: str = "", ok: bool = True) -> str: return _page("lists", _sync_grid_html(_gs()["config"]()) or """<div class="status-label">No target yet.</div>""", note, ok)

# --- JSON: the whole file, for whatever the other screens have no field for ---

def _json_page(note: str = "", ok: bool = True, typed: str = None, anyway: bool = False) -> str:
    """The rules file as it stands, as a tree or as text; always there, also when the file cannot be read as JSON or another page cannot be drawn from it. typed: what was sent and refused, shown again as it was. anyway: it was refused for its content only, so it can be saved all the same."""
    gs = _gs()
    text = gs["raw"]() if typed is None else typed
    try: value, broken = json.loads(text), ""
    except json.JSONDecodeError as e: value, broken = text, f"not valid JSON: {e.msg} at line {e.lineno} column {e.colno}"
    try: problems = [] if broken or typed is not None else gs["check_config"](value)
    except Exception as e: problems = [f"this cannot be checked: {type(e).__name__}: {e}"]
    known = "; ".join(f"""{UI.escape(c["id"])} = {UI.escape(c["label"])} ({UI.escape(c["url"])}, user {UI.escape(c["user"])})""" for c in gs["connections"]()) or "none yet"
    more = """<button class="ui-btn" name="anyway" value="1" title="Saved as it is, although the check has something against it. Pages that cannot work with it say so.">Save anyway</button>""" if anyway else ""
    return _page("json", f"""{"".join(f'<div class="err-box">{UI.escape(x)}</div>' for x in problems + ([broken] if broken and typed is None else []))}{_json_near(text, broken) if broken else ""}
               <div class="status-label">Every rule there is: <span class="mono">{UI.escape(gs["config_path"])}</span>. A folder is sent when it stands under <span class="mono">targets / (target) / repos</span> as <span class="mono">"folder here": "repository there"</span>.</div>
               <div class="status-label">Connections (a target's connection_id): {known}</div>
               <form hx-post="{_P}/config" hx-target="#up-sync" hx-swap="outerHTML">{ENV["tools"]["built_ins"].json_tree("config", value if typed is None and not broken else text, doc="git_sync", view="text" if broken or typed is not None else "tree", opened=["/targets", *(f"/targets/{n}{k}" for n in value["targets"] for k in ("", "/repos"))] if isinstance(value, dict) and isinstance(value.get("targets"), dict) else (), rows=26)}<div class="form-actions">{more}<button class="ui-btn">Save</button></div></form>""", note, ok)

def _json_near(text: str, note: str) -> str:
    """The lines around the place a JSON error names, numbered, the named line marked."""
    found = re.search(r"line (\d+) column (\d+)", note)
    if not found: return ""
    n, lines = int(found[1]), text.splitlines()
    return f"""<pre class="err-box mono" style="font-size:.72rem;white-space:pre-wrap">{"".join(UI.escape(f"{'>' if i == n else ' '}{i:4} {lines[i - 1]}") + chr(10) for i in range(max(1, n - 3), min(len(lines), n + 2) + 1))}</pre>{'<div class="status-label">Often this line or the one above it is missing a comma, or has one too many.</div>' if "delimiter" in note else ""}"""

# --- Add a repository: a folder from here that has none yet, or one from a server that is not here yet ---

def _add_row(folder: str, repo: str, state: str, pick: str, fixed: bool = False) -> str:
    """One line of either list: a tick, the folder here (fixed: one that is here, so only named), the repository there, and how things stand."""
    box = lambda n, v, hint, w: f"""<input name="{n}|{UI.escape(pick)}" value="{UI.escape(v)}" class="module-select mono" style="flex:1 1 {w}rem;min-width:0;font-size:.72rem" placeholder="{hint}">"""
    return f"""<div class="list-row row" data-find="{UI.escape((folder + " " + repo).lower())}" style="flex-wrap:wrap;gap:.4rem">{f'<label class="row mono" style="flex:1 1 11rem;font-size:.78rem"><input type="checkbox" name="pick" value="{UI.escape(pick)}">{UI.escape(folder)}<input type="hidden" name="folder|{UI.escape(pick)}" value="{UI.escape(folder)}"></label>' if fixed else f'<input type="checkbox" name="pick" value="{UI.escape(pick)}">' + box("folder", folder, "folder here, e.g. modules/name", 10)}{box("repo", repo, "repository there", 15)}<span class="status-label" style="flex:1 1 9rem">{state}</span></div>"""

def _new_target_html(first: bool) -> str:
    """The form for another server or account to send to or take from."""
    servers = "".join(_opt(x["id"], f"""{x["label"]} - {x["user"]} @ {x["url"][:40]}""", False) for x in _gs()["connections"]())
    return f"""<details class="sec"{" open" if first else ""}><summary>A new target (another server or account)</summary><form hx-post="{_P}/target" hx-target="#up-sync" hx-swap="outerHTML" hx-indicator="#up-wait" class="row" style="flex-wrap:wrap;gap:.4rem"><input name="name" class="module-select" style="width:auto" placeholder="its name, e.g. github" required><label class="status-label">server <select name="conn" class="module-select" style="width:auto">{servers}</select></label><input name="owner" class="module-select" style="width:auto" placeholder="account or organisation (empty: the connection's own)"><button class="ui-btn">Make it</button></form><div class="status-label">It sends without ever writing over newer work there, and keeps a copy of what a pull replaces. Every other rule: JSON.</div></details>"""

async def _add_page(request: Request, target: str = "", note: str = "", ok: bool = True) -> str:
    """For one target: the folders here it is not sent yet, each with the repository it would get and whether that has to be made; and the repositories there that are not taken yet."""
    gs, c = _gs(), _gs()["config"]()
    if not gs["connections"](): return _page("add", """<div class="status-label">No git server is known yet: make a connection (address, account, key) under Keys > Open Git Manager.</div>""", note, ok)
    names = gs["targets"](c)
    if not names: return _page("add", _new_target_html(True), note, ok)
    target = target if target in names else names[0]
    t, pick = c["targets"][target], "".join(_opt(n, n, n == target) for n in names)
    try: there, unread = await asyncio.to_thread(gs["offers"], t["connection_id"]), ""
    except Exception as e: there, unread = [], f"{e}" if isinstance(e, ValueError) else f"{type(e).__name__}: {e}"
    ours = {x["name"].lower(): x for x in there if x["owner"].lower() == t["owner"].lower()}
    private, sends, never = (t.get("create") or {}).get("private", True), t.get("push", "force") != "none", t.get("create_missing", "ask") == "no"
    def state(repo):
        if unread: return "not known whether it exists there"
        if x := ours.get(repo.lower()): return f"""<b>exists there</b>, changed {x["changed"] or "never"}"""
        return "does not exist there" if never else f"""<b>will be created</b>, {"private" if private else "public"}"""
    out = "".join(_add_row(p, ours[repo.lower()]["name"] if repo.lower() in ours else repo, state(repo), f"out{i}", True) for i, (p, repo) in enumerate(gs["unlisted"](target).items()))
    taken = {r.lower() for r in gs["repos"](c, target, "pull").values()}
    into = [x for k, x in ours.items() if k not in taken]
    back = "".join(_add_row(x["folder"], x["name"], f"""{"a folder of this name is here" if x["here"] else "not here yet"}, changed {x["changed"] or "never"}{", archived" if x["archived"] else ""}""", f"in{i}") for i, x in enumerate(into))
    others = len(there) - len(ours)
    find = """<input class="module-select" style="width:14em" placeholder="find" oninput="var q=this.value.toLowerCase();this.closest('form').querySelectorAll('[data-find]').forEach(function(r){r.style.display=r.dataset.find.indexOf(q)<0?'none':''})">"""
    form = lambda way: f"""<form hx-post="{_P}/add" hx-target="#up-sync" hx-swap="outerHTML" hx-indicator="#up-wait" style="display:flex;flex-direction:column;gap:.3rem"><input type="hidden" name="target" value="{UI.escape(target)}"><input type="hidden" name="way" value="{way}">"""
    send = f"""<button class="ui-btn" name="now" value="1" hx-confirm="Send the ticked folders to {UI.escape(t["owner"])} on {UI.escape(target)} now? Repositories that do not exist there are created{"" if t.get("push", "force") != "force" else "; one that exists gets exactly what is here (what it had is kept here as a branch)"}.">Add, create and send</button>""" if sends and not never else ""
    off = "" if sends else f"""<div class="row" style="flex-wrap:wrap"><span class="err-box">This target only takes: nothing is sent to it from this portal.</span><button type="button" class="ui-btn" hx-post="{_P}/sends" hx-vals='{{"target": "{UI.escape(target)}"}}' hx-target="#up-sync" hx-swap="outerHTML" title="push: safe - never over newer work there">Let it send too</button></div>"""
    fetch = f"""{form("in")}{find if len(into) > 12 else ""}<div class="scroll-pane" style="max-height:45vh">{back}</div><div class="row" style="flex-wrap:wrap"><button class="ui-btn" name="now" value="1" title="A new module shows after the portal has restarted.">Add and fetch</button><button class="ui-btn" title="Only written into the list; the next Pull fetches it">Only add to the list</button></div></form>""" if into else ""
    return _page("add", f"""<div class="row" style="flex-wrap:wrap"><label class="status-label">Target <select name="target" class="module-select" style="width:auto" hx-get="{_P}/show?what=add" hx-target="#up-sync" hx-swap="outerHTML" hx-indicator="#up-wait">{pick}</select></label><span class="status-label">{UI.escape(t["owner"])}</span></div>{f'<div class="err-box">The server did not say what it has: {UI.escape(unread)}</div>' if unread else ""}
               <b>From here to {UI.escape(target)}</b><div class="status-label">Folders of this portal that are not sent there yet. The repository does not have to exist.</div>{off}
               {form("out")}<div>{out}{_add_row("", "", "any other folder", "outx")}</div><div class="row" style="flex-wrap:wrap;position:sticky;bottom:0;background:var(--bg);padding:.3rem 0">{send}<button class="ui-btn" title="Only written into the list; the next Push sends it">Only add to the list</button></div></form>
               <b>From {UI.escape(target)} to here</b><div class="status-label">{f"{len(into)} there that are not taken yet." if into else "Everything there is on the list." if not unread else "Not known."}{f" {others} more belong to other accounts: make a target for them." if others else ""}</div>
               {fetch}{_new_target_html(False)}""", note, ok)

@router.post("/add", response_class=HTMLResponse)
async def add(request: Request):
    if not _is_admin(request): return HTMLResponse(_sync_page(request, note="Only a portal admin adds repositories.", ok=False))
    f, gs = await request.form(), _gs()
    target, op = str(f["target"]), "push" if f.get("way") == "out" else "pull"
    said = lambda k, p: str(f.get(f"{k}|{p}", "")).strip().strip("/")
    chosen = {said("folder", p): said("repo", p) for p in [*f.getlist("pick"), *(["outx"] if said("folder", "outx") else [])]}   # a line written by hand needs no tick
    if not chosen: return HTMLResponse(await _add_page(request, target, "Tick what to add, or write a folder and a repository in the last line.", False))
    if op == "push" and (gone := [p for p in chosen if p and ".." not in p and not Path(p).is_dir()]): return HTMLResponse(await _add_page(request, target, f"""not added: there is no folder {", ".join(gone)} here""", False))
    if bad := gs["add_repos"](target, chosen): return HTMLResponse(await _add_page(request, target, "not added: " + "; ".join(bad), False))
    if not f.get("now"): return HTMLResponse(_sync_page(request, target, note=f"""{len(chosen)} added to {target}. {"Push sends" if op == "push" else "Pull fetches"} it."""))
    try: out = await gs["run"](op, target, list(chosen), request.state.user, "", create=op == "push")
    except Exception as e: return HTMLResponse(_sync_page(request, target, note=f"""added to {target}, not {"sent" if op == "push" else "fetched"}: {e}""", ok=False))
    done = sum(x.startswith(("pushed", "pulled", "cloned", "same as")) for x in out["results"].values())
    return HTMLResponse(_sync_page(request, target, out, f"""{len(chosen)} added to {target}, {done} {"sent" if op == "push" else "fetched"}: see Result{" - restarting the portal in 2 s; reload in a few seconds" if out["restart"] else ""}""", done == len(chosen)))

@router.post("/target", response_class=HTMLResponse)
async def add_target(request: Request):
    if not _is_admin(request): return HTMLResponse(_sync_page(request, note="Only a portal admin makes targets.", ok=False))
    f, gs = await request.form(), _gs()
    name, conn = str(f.get("name", "")).strip(), str(f.get("conn", ""))
    bad = gs["new_target"](name, conn, str(f.get("owner", "")).strip() or next((x["user"] for x in gs["connections"]() if x["id"] == conn), ""), push="safe", pull="replace")
    return HTMLResponse(await _add_page(request, name, "not made: " + "; ".join(bad) if bad else f"{name} is made. Now choose what it is sent and what is taken from it.", not bad))

@router.post("/sends", response_class=HTMLResponse)
async def sends(request: Request):
    """A target that only takes is sent to as well from now on, never over newer work there."""
    if not _is_admin(request): return HTMLResponse(_sync_page(request, note="Only a portal admin changes a target.", ok=False))
    target, c = str((await request.form()).get("target", "")), _gs()["config"]()
    c["targets"][target]["push"] = "safe"
    bad = _gs()["save_config"](json.dumps(c))
    return HTMLResponse(await _add_page(request, target, "not changed: " + "; ".join(bad) if bad else f"{target} is sent to as well now.", not bad))

# --- Keys: whether each connection still works ---

async def _keys_page(request: Request) -> str:
    """Every connection asked once whether its key works, all at the same time."""
    conns, c = _gs()["connections"](), _gs()["config"]()
    async def one(x):
        try: return x, await asyncio.to_thread(_gs()["check"], x["id"])
        except Exception as e: return x, {"ok": False, "said": f"""the key kept here cannot be read ({type(e).__name__}): give it again on the Git Manager page"""}
    word = lambda k: ("works", "var(--accent)") if k["ok"] else ("REFUSED", "#ff6b6b") if k["ok"] is False else ("not known", "var(--text_muted)")
    rows = "".join(f"""<tr><td><b style="color:{word(k)[1]}">{word(k)[0]}</b></td><td>{UI.escape(x["label"] or x["id"])}</td><td class="status-label">{UI.escape(k["said"])}</td><td class="status-label">{UI.escape(", ".join(n for n in _gs()["targets"](c) if c["targets"][n].get("connection_id") == x["id"])) or "-"}</td></tr>""" for x, k in await asyncio.gather(*map(one, conns)))
    return _page("keys", f"""<table class="data-table" style="width:100%"><tr><th></th><th>Connection</th><th></th><th>Used by</th></tr>{rows}</table><div class="row"><button class="ui-btn" hx-get="{_P}/show?what=keys" hx-target="#up-sync" hx-swap="outerHTML" hx-indicator="#up-wait">Ask again</button><button class="ui-btn" onclick="htmx.ajax('POST','/im/in',{{values:{{type:'_portal_open_tab',path:'/tool/git_manager/',label:'Git Manager',id:'git-manager-tab',lvl:0}},swap:'none'}})">Open Git Manager</button><span class="status-label">A key is changed there: Connections, Change, Token, Save.</span></div>""" if conns else """<div class="status-label">No connection yet: Git Manager has the form.</div>""")

# --- Pages and what they send ---

@router.get("/")
async def root(request: Request):
    return ENV["templates"].TemplateResponse(name="base.html", request=request, context={"request": request, "user": request.state.user, "nesting_level": 1, "shell_id": IM.branch_id, "toolbars": {}, "content": f"""<div class="scroll-pane" style="padding:.6rem">{await _drawn(request)}</div>"""})

async def _drawn(request: Request, what: str = "sync", target: str = "") -> str:
    """A screen, or for an admin the JSON page with the reason when the rules file does not allow it to be drawn."""
    if what != "sync" and not _is_admin(request): return _sync_page(request, note="Only a portal admin changes lists and keys.", ok=False)
    if what == "json": return _json_page()
    try: return _lists_page() if what == "lists" else await _add_page(request, target) if what == "add" else await _keys_page(request) if what == "keys" else _sync_page(request, target)
    except (KeyError, TypeError, AttributeError, ValueError) as e:
        traceback.print_exc()
        return _json_page(f"This page cannot be drawn from what the file says ({type(e).__name__}: {e}). Here is the file.", False) if _is_admin(request) else _page("sync", "", "The rules of this portal cannot be read; an admin can put them right.", False)

@router.get("/show", response_class=HTMLResponse)
async def show(request: Request, target: str = "", what: str = "sync"): return HTMLResponse(await _drawn(request, what, target))

@router.post("/run", response_class=HTMLResponse)
async def sync_run(request: Request):
    form = await request.form()
    target, op = str(form.get("target", "")), form.get("op") if form.get("op") in ("status", "pull", "push", "export") else "status"
    paths = [p for p in form.getlist("paths")]
    if form.get("only_missing"): paths = [p for p, r in (_gs()["last"]().get("results") or {}).items() if r.startswith(f"missing on {target} - Create")]   # the Create & push button: only the folders the last run found missing
    try: out = await (_gs()["export"](target, paths, request.state.user, _export_given(form)) if op == "export" else _gs()["run"](op, target, paths, request.state.user, str(form.get("message", "")).strip(), create=bool(form.get("create"))))
    except ValueError as e: return HTMLResponse(_sync_page(request, target, note=str(e), ok=False))
    except Exception as e:   # a key that cannot be read, git missing: an unanswered button would say nothing at all
        traceback.print_exc()
        return HTMLResponse(_sync_page(request, target, note=f"{op} did not run: {type(e).__name__}: {e}", ok=False))
    if op == "export": return HTMLResponse(_sync_page(request, target, out, f"""export: {len(out["results"])} folder(s) in {out["file"]} ({round(out["size"] / 1048576, 1)} MB) - download it under Exports below"""))
    return HTMLResponse(_sync_page(request, target, out, f"""{op}: {len(out["results"])} folder(s){" - restarting the portal in 2 s; reload in a few seconds" if out["restart"] else ""}"""))

@router.post("/mine", response_class=HTMLResponse)
async def sync_mine(request: Request):
    f = await request.form()
    target = str(f.get("target", ""))
    try: note = _gs()["set_mine"](getattr(request.state.user, "username", ""), getattr(request.state.user, "role", "") == "admin", target, str(f.get("connection_id", "")), str(f.get("name", "")), str(f.get("email", "")))
    except ValueError as e: return HTMLResponse(_sync_page(request, target, note=str(e), ok=False))
    return HTMLResponse(_sync_page(request, target, note=f"yours {note}"))

@router.get("/progress", response_class=HTMLResponse)
async def sync_progress(request: Request):
    pr = _gs()["progress"]()
    return HTMLResponse(f"""{pr["op"]} {pr["done"]} of {pr["total"]}{" - now " + UI.escape(", ".join(pr["current"][:3])) if pr.get("current") else ""} ({round(time.time() - pr["started"])} s)""" if pr else "")

@router.get("/export")
async def sync_export_file(request: Request, file: str):
    rec = next((x for x in _gs()["exports"]() if x["file"] == file), None)
    if not rec or not _may_export(request, rec): raise HTTPException(404, "no such export of yours")
    return FileResponse(_gs()["export_path"](file), filename=file, media_type="application/zip")

@router.post("/exports/remove", response_class=HTMLResponse)
async def sync_exports_remove(request: Request):
    mine = {x["file"] for x in _gs()["exports"]() if _may_export(request, x)}
    files = [f for f in (await request.form()).getlist("files") if f in mine]
    return HTMLResponse(_sync_exports_html(request, "; ".join(_gs()["drop_exports"](files)) if files else "nothing ticked"))

@router.post("/config", response_class=HTMLResponse)
async def sync_config(request: Request):
    if not _is_admin(request): return HTMLResponse(_sync_page(request, note="Only a portal admin changes the lists.", ok=False))
    form = await request.form()
    text = str(form.get("config", ""))
    if not (problems := _gs()["save_config"](text, bool(form.get("anyway")))): return HTMLResponse(_json_page("Saved."))
    return HTMLResponse(_json_page("not saved: " + "; ".join(problems), False, text, not re.match("not valid JSON|the whole and|target .* has to be a group", problems[0])))

@router.post("/grid", response_class=HTMLResponse)
async def sync_grid(request: Request):
    """The folders-by-target ticks written into each target's lists."""
    if not _is_admin(request): return HTMLResponse(_sync_page(request, note="Only a portal admin changes the lists.", ok=False))
    form, gs = await request.form(), _gs()
    c = gs["config"]()
    for n in gs["targets"](c): c = gs["set_lists"](c, n, form.getlist(f"{n}|push"), form.getlist(f"{n}|pull"), bool(form.get(f"{n}|white")))
    problems = gs["save_config"](json.dumps(c, indent=2))
    return HTMLResponse(_lists_page("Saved." if not problems else "not saved: " + "; ".join(problems), not problems))

