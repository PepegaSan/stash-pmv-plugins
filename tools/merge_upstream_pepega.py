"""Merge upstream stashui / pmvGenerator into Pepega forks without losing fork-only files."""

import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGINS = os.path.join(ROOT, "plugins")
UPSTREAM = "upstream/main"

PEPEGA_STASHUI_KEEP = [
    "pepega-stashui.yml",
    "classic/classic.js",
    "app/js/plugin-host.js",
    "app/js/views/player.js",
    "app/js/views/plugins.js",
]

PEPEGA_PMV_KEEP = [
    "pepega-pmvGenerator.yml",
    "pmvGenerator.js",
    "pmvGenerator.css",
    "app/js/config.js",
    "app/index.html",
]

API_MARKER_SNIPPET = """
  if (data && /sceneMarker(Create|Update|Destroy)/i.test(query)) {
    const input = (variables && (variables.input || variables.i)) || {};
    window.dispatchEvent(
      new CustomEvent("kb:scene-markers-changed", {
        detail: {
          sceneId: input.scene_id != null ? input.scene_id : null,
          marker: data.sceneMarkerCreate || data.sceneMarkerUpdate || null,
        },
      })
    );
  }
"""


def git_show(path):
    out = subprocess.run(
        ["git", "show", f"{UPSTREAM}:{path}"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    if out.returncode != 0:
        return None
    return out.stdout


def list_upstream_tree(prefix):
    out = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", UPSTREAM, prefix],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [p for p in out.stdout.splitlines() if p.startswith(prefix)]


def backup_files(base, keep_rels, backup_root):
    os.makedirs(backup_root, exist_ok=True)
    for rel in keep_rels:
        src = os.path.join(base, rel)
        if not os.path.isfile(src):
            continue
        dst = os.path.join(backup_root, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)


def restore_files(base, keep_rels, backup_root):
    for rel in keep_rels:
        src = os.path.join(backup_root, rel.replace("/", os.sep))
        if not os.path.isfile(src):
            continue
        dst = os.path.join(base, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)


def merge_tree(upstream_prefix, dest_dir, skip_names):
    paths = list_upstream_tree(upstream_prefix)
    upstream_name = upstream_prefix.split("/")[-1]
    for full in paths:
        rel = os.path.relpath(full, upstream_prefix)
        if rel.replace("\\", "/") in skip_names:
            continue
        if rel.endswith(f"{upstream_name}.yml"):
            continue
        data = git_show(full)
        if data is None:
            continue
        out = os.path.join(dest_dir, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as f:
            f.write(data)


def patch_pepega_railcfg(path):
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        s = f.read()
    needle = '{ action: "pmv", label: "PMV Generator", icon: "music", plugin: "pmvGenerator" },'
    repl = '{ action: "pmv", label: "PMV Generator Pepega", icon: "music", plugin: "pepega-pmvGenerator" },'
    if needle in s:
        s = s.replace(needle, repl, 1)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(s)


def patch_pepega_main(path):
    """Re-apply Pepega fork hooks after upstream main.js is merged in."""
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        s = f.read()
    if "awaitPluginHostFor" in s and "pepega-pmvGenerator" in s:
        return
    if 'import { bootPluginHost } from "./plugin-host.js";' not in s:
        # the railcfg import grows over time ({ visibleRail }, { visibleRail, navIcon }, …)
        s = re.sub(
            r'^(import \{[^}]*\} from "\./railcfg\.js";\n)',
            lambda m: m.group(1)
            + 'import { bootPluginHost } from "./plugin-host.js";\n\n'
            "let pluginHostReady = Promise.resolve();\n\n",
            s,
            count=1,
            flags=re.M,
        )
    else:
        s = s.replace(
            "const pluginHostReady = bootPluginHost();\n",
            "let pluginHostReady = Promise.resolve();\n",
            1,
        )
    # upstream declares r with const or let, depending on the version
    old_route = re.compile(
        r"async function route\(\) \{\n"
        r"  try \{\n"
        r"    await pluginHostReady;\n"
        r"  \} catch \(err\) \{\n"
        r'    console\.error\("\[Stash UI\] plugin host failed", err\);\n'
        r"  \}\n"
        r"  (const|let) r = parseHash\(\);"
    )
    plain_route = re.compile(r"async function route\(\) \{\n  (const|let) r = parseHash\(\);")

    def new_route(m):
        return (
            "async function awaitPluginHostFor(view) {\n"
            '  if (view !== "player" && view !== "plugins") return;\n'
            "  try {\n"
            "    await pluginHostReady;\n"
            "  } catch (err) {\n"
            '    console.error("[Stash UI] plugin host failed", err);\n'
            "  }\n"
            "}\n"
            "async function route() {\n"
            f"  {m.group(1)} r = parseHash();\n"
            "  await awaitPluginHostFor(r.view);"
        )

    if old_route.search(s):
        s = old_route.sub(new_route, s, count=1)
    elif "await awaitPluginHostFor(r.view)" not in s:
        s = plain_route.sub(new_route, s, count=1)
    if "pluginHostReady = bootPluginHost();" not in s:
        s = s.replace(
            "  renderRail();\n  try {\n    app.favId = await favoriteTagId(false);",
            "  renderRail();\n  pluginHostReady = bootPluginHost();\n  try {\n    app.favId = await favoriteTagId(false);",
            1,
        )
    s = s.replace(
        'export const PMV_PAGE = "/plugin/pmvGenerator/assets/index.html?from=stashui";',
        'export const PMV_PAGE = "/plugin/pepega-pmvGenerator/assets/index.html?from=pepega-stashui";',
    )
    s = s.replace(
        'const pmv = plugins.find((p) => p.enabled && (norm(p.id) === "pmvgenerator" || norm(p.name) === "pmvgenerator"));',
        "const pmv = plugins.find(\n"
        '      (p) => p.enabled && (norm(p.id) === "pepegapmvgenerator" || norm(p.name) === "pmvgeneratorpepega")\n'
        "    );",
    )
    s = s.replace(
        'loadExtensions(plugins.filter((p) => p.enabled && norm(p.id) !== "stashui"))',
        'loadExtensions(plugins.filter((p) => p.enabled && norm(p.id) !== "stashui" && norm(p.id) !== "pepegastashui"))',
    )
    s = s.replace(
        'const OWN = new Set(["stashui", "mediastorm", "pmvgenerator"]);',
        'const OWN = new Set(["pepega-stashui", "mediastorm", "pepegapmvgenerator"]);',
    )
    # upstream moves lines around – say so instead of shipping a main.js that fails at startup
    for hook in (
        'import { bootPluginHost } from "./plugin-host.js";',
        "await awaitPluginHostFor(r.view);",
        "pluginHostReady = bootPluginHost();",
        "/plugin/pepega-pmvGenerator/assets/index.html",
        '"pepegapmvgenerator"',
        '!== "pepegastashui"',
    ):
        if hook not in s:
            print(f"warn: main.js Pepega hook missing, patch by hand: {hook}", file=sys.stderr)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def patch_api_js(path):
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        s = f.read()
    if "kb:scene-markers-changed" in s:
        return
    needle = "  return json.data;"
    if needle not in s:
        print("warn: could not patch api.js marker events", file=sys.stderr)
        return
    insert = "  const data = json.data;" + API_MARKER_SNIPPET + "\n  return data;"
    s = s.replace("  const data = json.data;\n  return data;", insert, 1)
    if "const data = json.data" not in s or "kb:scene-markers-changed" not in s:
        s = s.replace(
            needle,
            "  const data = json.data;" + API_MARKER_SNIPPET + "\n  return data;",
            1,
        )
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def write_pepega_yml(path, upstream_version):
    with open(path, encoding="utf-8") as f:
        s = f.read()
    import re

    s = re.sub(r"^version:\s*\S+", f"version: {upstream_version}", s, count=1, flags=re.M)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def upstream_version(yml_path):
    data = git_show(yml_path)
    if not data:
        return "0"
    import re

    m = re.search(rb"^version:\s*(\S+)", data, re.M)
    return m.group(1).decode() if m else "0"


def patch_pepega_redgifs(path):
    """RedGifs detour must go through pepega-pmvGenerator's backend, not the original plugin (may be disabled)."""
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        s = f.read()
    if "window.PMVGEN_PLUGIN" in s:
        return
    needle = 'const PLUGIN = "pmvGenerator";'
    if needle not in s:
        print("warn: could not patch redgifs.js plugin id (RedGifs may call the original plugin)", file=sys.stderr)
        return
    s = s.replace(
        needle,
        'const PLUGIN = window.PMVGEN_PLUGIN || "pmvGenerator"; // plugin whose backend does the RedGifs detour (the Pepega build sets its own, see config.js)',
        1,
    )
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def main():
    stashui_v = upstream_version("plugins/stashui/stashui.yml")
    pmv_v = upstream_version("plugins/pmvGenerator/pmvGenerator.yml")

    pepega_ui = os.path.join(PLUGINS, "pepega-stashui")
    pepega_pmv = os.path.join(PLUGINS, "pepega-pmvGenerator")
    pinned_pmv = os.path.isfile(os.path.join(pepega_pmv, "upstream.json"))
    bui = os.path.join(ROOT, ".merge_backup_pepega_stashui")
    bpmv = os.path.join(ROOT, ".merge_backup_pepega_pmv")

    backup_files(pepega_ui, PEPEGA_STASHUI_KEEP, bui)
    if not pinned_pmv:
        backup_files(pepega_pmv, PEPEGA_PMV_KEEP, bpmv)

    skip = set(PEPEGA_STASHUI_KEEP)
    merge_tree("plugins/stashui", pepega_ui, skip)
    restore_files(pepega_ui, PEPEGA_STASHUI_KEEP, bui)
    write_pepega_yml(os.path.join(pepega_ui, "pepega-stashui.yml"), stashui_v)
    patch_api_js(os.path.join(pepega_ui, "app/js/api.js"))
    patch_pepega_main(os.path.join(pepega_ui, "app/js/main.js"))
    patch_pepega_railcfg(os.path.join(pepega_ui, "app/js/railcfg.js"))

    if not pinned_pmv:
        skip_pmv = set(PEPEGA_PMV_KEEP)
        merge_tree("plugins/pmvGenerator", pepega_pmv, skip_pmv)
        restore_files(pepega_pmv, PEPEGA_PMV_KEEP, bpmv)
        patch_pepega_redgifs(os.path.join(pepega_pmv, "app/js/redgifs.js"))

    yml = os.path.join(pepega_pmv, "pepega-pmvGenerator.yml")
    if not pinned_pmv and os.path.isfile(yml):
        write_pepega_yml(yml, pmv_v)

    shutil.rmtree(bui, ignore_errors=True)
    if not pinned_pmv:
        shutil.rmtree(bpmv, ignore_errors=True)
    print(f"pepega-stashui merged from upstream stashui {stashui_v}")
    if pinned_pmv:
        print("pepega-pmvGenerator kept: pinned fork; update its core with a three-way merge")
    else:
        print(f"pepega-pmvGenerator merged from upstream pmvGenerator {pmv_v}")


if __name__ == "__main__":
    main()
