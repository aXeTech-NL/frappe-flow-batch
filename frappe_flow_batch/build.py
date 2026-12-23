"""Build the extended full-page Flow island without changing framework sources or assets."""

import shutil
import subprocess
import tempfile
from pathlib import Path

from frappe.utils import get_bench_path


def build_flow(built_apps):
    if not {"frappe", "frappe_flow_batch"}.intersection(built_apps):
        return
    bench = Path(get_bench_path())
    source = bench / "apps/frappe/flow"
    adapter = Path(__file__).parent / "integrations/flow"
    # Use the installed framework's own locked toolchain, as the stock Flow build does.
    if not (source / "node_modules/.bin/vite").exists():
        subprocess.run(["yarn", "install", "--frozen-lockfile", "--production=false"], cwd=source, check=True)
    with tempfile.TemporaryDirectory(dir=bench, prefix=".flow-batch-build-") as temp:
        root = Path(temp)
        flow = root / "flow"
        shutil.copytree(source / "frontend/src", flow / "frontend/src")
        (flow / "node_modules").symlink_to(source / "node_modules", target_is_directory=True)
        for name in ("build-islands.mjs", "container-queries.mjs", "package.json"):
            shutil.copyfile(source / name, flow / name)
        # Frappe 16.68 moved the trigger editor into @framework/ui. Only the batch
        # island should resolve its imports to the extended settings components.
        settings_patch = "flow-trigger-events.patch"
        if not (flow / "frontend/src/settings/FieldControl.vue").is_file():
            shutil.copytree(source.parent / "ui/src", flow / "ui/src")
            settings_patch = "flow-trigger-events-shared.patch"
        # Anchor git apply here even on a Bench nested inside another Git repository.
        subprocess.run(["git", "init", "--quiet"], cwd=root, check=True)
        for name in ("flow-batch-page.patch", "flow-batch-sidebar.patch", settings_patch):
            patch = adapter / name
            # Some upgrading benches may still have the equivalent frontend edits.
            args = ["git", "apply", "--check", "--reverse", str(patch)]
            if subprocess.run(args, cwd=root, capture_output=True, check=False).returncode:
                subprocess.run(["git", "apply", str(patch)], cwd=root, check=True)
        for component in ("BatchPage.vue", "BatchSidebar.vue", "BatchSidebarRows.vue"):
            shutil.copyfile(adapter / component, flow / "frontend/src/pages" / component)
        # Keep the upstream build plugins, including its CSS scan and shadow-root handling.
        # Only ownership and the manifest key differ; never write into frappe/dist/flow.
        build = (flow / "build-islands.mjs").read_text()
        for old, new in [
            ('app: "frappe",', 'app: "frappe_flow_batch",'),
            ('entries: { "frappe.flow.chat":', 'entries: { "frappe_flow_batch.chat":'),
        ]:
            if build.count(old) != 1:
                raise RuntimeError(f"Unsupported Flow build entry: expected {old}")
            build = build.replace(old, new)
        (flow / "build-islands.mjs").write_text(build)
        subprocess.run(["node", "build-islands.mjs", "--production"], cwd=flow, check=True)
