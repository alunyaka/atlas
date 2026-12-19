"""Create isolated local Git repositories from the bundled examples."""

import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from .admin import Store, home, permissions


SAMPLE_LINKS = {
    # Local samples have no remote web UI. Pin public files by blob ID and commit.
    "helpdesk": (
        "tests/test_flow.py",
        "39fa4fc8c6899cdd53b5fdfbf3074c675ffe7536",
        "0f96d0b7e777bf365a5b80d77e881c32c904fd71",
    ),
    "storefront": (
        "tests/test_add_to_korzina.py",
        "04a62cbef048820e9eed708c12f30c8314d8c705",
        "e9f4f8bf1b59480f2f14735cff8037491e5beaf0",
    ),
    "atlas": {
        "tests/browser_lens.py": "ac1fd359a7c0dab455151e23a10046450b775d0d",
        "tests/test_lens_catalog.py": "c6bc9f3734bbf2e9591b4b857251c4187d6db806",
        "tests/test_lens_changes.py": "bdf8405d84443b0bb7c5d297d7213a84425c2e23",
        "tests/test_lens_delivery.py": "3da3683e0f7600336b2dab27e84209349fff6763",
        "tests/test_lens_packages.py": "206b04d9353a98d4652f751e3c86c902d2227dc2",
        "tests/test_lens_scan.py": "e1380afc2b25f2d67308f6e44b9d3dcf20bac953",
        "tests/test_lens_schemas.py": "241a493a4950d9124ab0afb0e42a1ac8133d6733",
        "tests/test_lens_view.py": "e85ad82b51d1952f1df209a7821ca2812dc8f877",
        "tests/test_lens_background.py": "a1a2d02f9ba2e05f09d8994671babd49760214cd",
        "tests/test_lens_index_store.py": "affa69835deabe105b3f59e6fbd7877001168919",
        "tests/test_lens_indexer.py": "607ca1a1c073820c00e49bf832dd4298fae4f3b4",
        "tests/test_lens_projections.py": "06cb9dc640b0e4630c9310a1b209bdeaa78002c0",
        "tests/test_catalog_benchmark.py": "f2bb666a9dfda3e793c5b92a8067d73dc23add4f",
        "tests/test_catalog_sql.py": "0ce31355139ab299d1e38503ef0d9704c57fd767",
        "tests/test_incremental.py": "e452913d4b3a38764ead44e56d37a3c25f8990f2",
        "tests/test_index_process.py": "c83ae5c56f094df843dad851f28fdce865db72f3",
        "tests/test_large_graph.py": "665c725fded46168220b10ff783780bbb920b5e6",
        "tests/browser_unified.py": "1cb2df437e8005b536f969c2c6bd1b567676ce8f",
        "tests/test_lens_organization.py": "170a825e8d0ae86b78626c0550aab133a5403da0",
        "tests/test_lens_project.py": "b59ea04e7d5145a7bd9d18f911ca947f96722948",
        "tests/test_lens_session.py": "311428fbe72ba616304efc548435c4de5e1487c8",
        "tests/browser_architecture.py": "8c04a751fc9e3d28067c91ec8e4845683409c3e1",
        "tests/browser_audit.py": "2624fbf6c3b6449cc99cb3de1dce03b747d85f25",
        "tests/browser_audit_demo.py": "47a0f96c825d8a413098a53c363220684b8c6c0d",
        "tests/browser_canvas.py": "5e52bfc95ed65eecb813a23269592583ebe8f29a",
        "tests/browser_catalog.py": "c670d0749f84387143aab28b40f2d8230c357936",
        "tests/browser_company.py": "fd36ff9e7bc8d54cee78230d6af359eef1bd7677",
        "tests/browser_coverage.py": "f71d5503af799255d27445c201dca9e3ead978f4",
        "tests/browser_dsl_v1.py": "1f6c6f535dc1e27f296db60990dc3466e1f2dddf",
        "tests/browser_explore.py": "f2b359b6171a59b0ee1429c8c7202adfedfabbc1",
        "tests/browser_features.py": "6ffb83784642950afd6ce751ac1e45b6a0f8908f",
        "tests/browser_focus.py": "dea32bf8da16f8088c453ef7197b9fabe43c5ab2",
        "tests/browser_journeys.py": "9d5029831c1cb23e4ec67ee78beb6a5079efd509",
        "tests/browser_navigation.py": "69d5cec262e1c7a977a4b2cdfdcec41e8c591e4a",
        "tests/browser_pipeline.py": "482dc829bc6ad9685cd3f14f031764ea45f6028e",
        "tests/browser_playback.py": "0c21b5f57b23b97411d70db39f761257a100fc4f",
        "tests/browser_plugins.py": "bb715bf032a49496c7b03785bc36dd77780635d7",
        "tests/browser_recheck.py": "f2d70e4d8bb43efa433c740059aa892735378ab5",
        "tests/browser_review.py": "766a54513f9e7c5999b714abdfcff208c85e6456",
        "tests/browser_settings.py": "b122a9caca03258d9bc0a9e0f6061cddcb40e120",
        "tests/browser_smoke.py": "e7c7143b07138869313268915fe854b63cdcb1c3",
        "tests/browser_studio.py": "71155c66f25071ad9ad775efaab0941c08561aaf",
        "tests/test_administration.py": "1429375b06995f62c1259afe5d4d4d10c2e4a911",
        "tests/test_agent_cli.py": "83a2ce1c867f2fa8d1eaa4b3a335d3ee86268e60",
        "tests/test_annotations.py": "0506e302783e9fc834f17cbd598b54214a772096",
        "tests/test_architecture.py": "ec01e2d429e213caaf18c316deb5b86446e70ec9",
        "tests/test_audit_api.py": "a6556427d116bb01d4c6f8cd65fe0709d14fc7e0",
        "tests/test_company.py": "ed6c436a82f63e2ed4481af55f4337b1603831b7",
        "tests/test_comparison.py": "eae09e83e58218894cc141df238f30180ac30483",
        "tests/test_setup_macos.py": "58b4fcdaf24d6ca06ca6ebba66160d69f4608a28",
        "tests/test_demo_compose.py": "cfaba0d09143c70156d1a4cc0fd0644a5c7eaaa4",
        "tests/test_demo_update.py": "64aac0aa253637e421d32652c8e60d8aec40bb30",
        "tests/test_deviation.py": "becb46fe3c12df7f9d9bb4053f7ceed032edb1eb",
        "tests/test_dsl_v1.py": "5c73cb39a35dd4f4a546449bce457e270f83c9f3",
        "tests/test_evidence.py": "e0e35f816e69e0d0bdd4de59e59cd2c0a58e6e37",
        "tests/test_example.py": "0b0ebf6555c2859f4588a2343e74621fa5ea59eb",
        "tests/test_impact.py": "77f36f9095d9fde6a7a8c8f9fea1b22a1fd85aed",
        "tests/test_internal_build.py": "31188f7e158845203e37daa23865f13fd43d2bf5",
        "tests/test_inventory.py": "d270ae341d0b8f2e6fb0ae080063ab097fd0f81c",
        "tests/test_javascript_links.py": "9dbbc1bc2b2a3089ae4d0647ba379c12d07129d5",
        "tests/test_levels.py": "352985db31a760aeaa90277a05be2529f3f5ef23",
        "tests/test_local_demo.py": "aae2e167bbeb70faca9125932a93dc844d3fda7a",
        "tests/test_manifest.py": "29601a75d6e1d35de9c5a2a27639aab8b843f989",
        "tests/test_markers.py": "63ab6299f6694769a09b8a16e25f3dac1aa9b6da",
        "tests/test_observations.py": "eed98bfe58e2594b2ab11c92e98f2bdde724bf2e",
        "tests/test_pipeline.py": "c4bbb8cfbd98e3213d4786845213225c18e076f3",
        "tests/test_placements.py": "65c68d4260aef1ca7cca8635dbda4647101b7265",
        "tests/test_playback.py": "6b2758dcf38149e0fa39c6250733f3381db78f2d",
        "tests/test_plugins.py": "b1bca079adacd99120aea1f34504a5100ad10f1e",
        "tests/test_portable.py": "573b7292f42bf915508f4192a65424998976f5d8",
        "tests/test_recheck.py": "a8aa9d4f082b2c55ee946f3f9b2320766216bcaf",
        "tests/test_reconcile.py": "f9ecc0ff5b30540e31510c68019f387e4ad1317b",
        "tests/test_repo.py": "3039f6e9b90aede4eec53530720a6af26bfa933e",
        "tests/test_requirements.py": "a2837cb79e993aa0bdf94c698a27ed5d2dae876c",
        "tests/test_results.py": "78a73812373e94cd6753f84ba8556d972e25fdca",
        "tests/test_risk_metrics.py": "117de60b94dffaa1aa77717ce3cb72a3eedc1b36",
        "tests/test_sample_links.py": "93973c18ba0886f630bf87989c2367e8b7571169",
        "tests/test_self_demo.py": "8de5db5b59b2564333a1abd7743be6f45ac189c8",
        "tests/test_service.py": "b24602be8ceaf3fc137cb3b0a21b05dd0ffad31d",
        "tests/test_test_catalog.py": "055070c98f548314fb439cb9f3da93365e77e3da",
        "tests/test_traces.py": "62ef65566e84bd73cf083e78d0dd2f6a2f168bb9",
        "tests/test_validation.py": "a2acc675eb01bcf5107480dfc42d4c35f2fd3552",
        "tests/test_web.py": "5f6cba4611b4fc1dd1fe93f86c5f97bf5185b06a",
    },
}


def sample_links(repo, sha, tests, name):
    """Only offer demo permalinks for exact, pinned blobs. Check each file once."""
    from .links import permalink
    from .repo import RepoError

    if name == "atlas":
        known = SAMPLE_LINKS[name]
        origin = "28249cd5ad0580217b95a2e43bfdeb5bcd4892c0"
        prefix = ""
    else:
        filename, expected, origin = SAMPLE_LINKS[name]
        known = {filename: expected}
        prefix = f"examples/{name}/"
    locations = {key: test["marker"] for key, test in tests.items() if test.get("marker")}
    paths = {loc["path"] for loc in locations.values()} & known.keys()
    if not paths:
        return {}
    try:
        blobs = repo.regular_sources(sha, paths)
    except RepoError:
        return {}
    result = {}
    for key, loc in locations.items():
        path = loc["path"]
        if not known.get(path) or blobs.get(path) != known[path].encode("ascii"):
            continue
        url = permalink(
            "https://github.com/alunyaka/atlas",
            "github",
            origin,
            {**loc, "path": prefix + path},
        )
        result[key] = {"url": url, "sha": origin, "provider": "github", "sample": True}
    return result


def audit_report(revision, *, include_audit):
    """Run only the two bundled WSGI cases. No command, path or test name comes from a project."""
    cases = [
        ("qa_commit", "test_qa_can_only_commit_tests_in_a_working_branch",
         ["scope", "denied", "published", "conflict"]),
    ]
    if include_audit:
        cases.append(("qa_commit_audit", "test_qa_commit_writes_audit_once", ["audit"]))
    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory() as isolated:
        run = subprocess.run(
            [sys.executable, "-B", "tests/test_company.py", "-v",
             *("CompanyTests." + method for _, method, _ in cases)],
            cwd=root, env={"PATH": os.environ["PATH"], "HOME": isolated, "PYTHONPATH": str(root)},
            capture_output=True, text=True, timeout=90,
        )
    # unittest returns zero even if a test was skipped. Never turn a skip into a green report.
    if run.returncode or sum(line.endswith(" ... ok") for line in run.stderr.splitlines()) != len(cases):
        raise ValueError("Учебные проверки коммита не прошли. Проверьте tests/test_company.py.")
    return {
        "revision": revision,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "environment": "Учебный запуск Atlas · WSGI, Git, SQLite",
        "results": [
            {"test": key, "status": "passed", "checks": checks,
             "outcomes": {check: "passed" for check in checks},
             "steps": ["login", "protected", "create", "open", "denied", "save", "retry"]}
            for key, _, checks in cases
        ],
    }


def sample(state, name, title, *, audit_demo=True):
    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "core.hooksPath=/dev/null", *args], cwd=work, text=True
        ).strip()

    origin = state.home / "samples" / (name + ".git")
    origin.parent.mkdir(parents=True, exist_ok=True)
    if origin.exists():
        raise ValueError(f"{origin} уже существует. Пример не изменён.")
    repo = Path(__file__).resolve().parents[1]
    source = repo / "examples" / name
    root = {"atlas": "examples/atlas", "helpdesk": "atlas"}.get(name, ".")
    code = {"atlas": "tools,web", "helpdesk": "helpdesk"}.get(name, "")
    reports = []

    def commit(message):
        git("add", "--all")
        git("-c", "user.name=Atlas", "-c", "user.email=atlas@localhost", "commit", "-m", message)

    with TemporaryDirectory() as work:
        git("init", "-b", "main", "--template=")
        if name == "atlas":
            # Only include the public files used by the self-demo, never a user's
            # repository, build credentials, data directory or Git configuration.
            for path in (
                "compose.internal.yaml",
                "update-demo.sh",
                "tools/admin.py",
                "tools/agent.py",
                "tools/atlas.py",
                "tools/catalog.py",
                "tools/check_build.py",
                "tools/check_self.py",
                "tools/company.py",
                "tools/comparison.py",
                "tools/demo_git.py",
                "tools/demo_update.py",
                "tools/deviation.py",
                "tools/evidence.py",
                "tools/layers.py",
                "tools/benchmarks/__init__.py",
                "tools/benchmarks/catalog.py",
                "tools/lens/__init__.py",
                "tools/lens/__main__.py",
                "tools/lens/catalog.py",
                "tools/lens/catalog_query.py",
                "tools/lens/catalog_store.py",
                "tools/lens/changes.py",
                "tools/lens/changes_policy.py",
                "tools/lens/core.py",
                "tools/lens/delivery.py",
                "tools/lens/delivery_plan.py",
                "tools/lens/delivery_release.py",
                "tools/lens/javascript.py",
                "tools/lens/packages.py",
                "tools/lens/pkg_data.py",
                "tools/lens/pkg_docker.py",
                "tools/lens/pkg_exports.py",
                "tools/lens/pkg_locks.py",
                "tools/lens/pkg_manifests.py",
                "tools/lens/pkg_workspace.py",
                "tools/lens/python_index.py",
                "tools/lens/schema_contracts.py",
                "tools/lens/schema_python.py",
                "tools/lens/schema_sources.py",
                "tools/lens/schema_sql.py",
                "tools/lens/schemas.py",
                "tools/lens/view.css",
                "tools/lens/view.html",
                "tools/lens/view.js",
                "tools/lens/viewer.py",
                "tools/lens/organization.py",
                "tools/lens/blob_cache.py",
                "tools/lens/catalog_sql.py",
                "tools/lens/process_worker.py",
                "tools/lens/index_store.py",
                "tools/lens/indexer.py",
                "tools/lens/projections.py",
                "tools/lens/project.py",
                "web/company-catalog.css",
                "web/company-catalog.js",
                "web/technical.js",
                "tools/links.py",
                "tools/local_demo.py",
                "tools/map.py",
                "tools/migrate.py",
                "tools/observations.py",
                "tools/pipeline.py",
                "tools/plugins.py",
                "tools/portable.py",
                "tools/publish.py",
                "tools/pytest_atlas.py",
                "tools/reconcile.py",
                "tools/repo.py",
                "tools/scan.py",
                "tools/seed.py",
                "tools/service.py",
                "tools/web.py",
                "web/coverage-table.js",
                "web/coverage-table.css",
                "web/recheck-model.js",
                "web/recheck.js",
                "web/comparison.css",
                "web/deviation.js",
                "web/metadata.js",
                "web/metadata.css",
                "web/pipeline.js",
                "web/settings.js",
                "web/settings.css",
                "web/model.js",
                "web/playback-focus.js",
                "web/trace.css",
                "web/annotations.js",
                "web/app.js",
                "web/architecture-details.js",
                "web/architecture-model.js",
                "web/architecture-navigation.js",
                "web/architecture-wires.js",
                "web/architecture.css",
                "web/architecture.js",
                "web/canvas-architecture.css",
                "web/canvas-architecture.js",
                "web/canvas-bindings.js",
                "web/canvas-flow.css",
                "web/canvas-flow.js",
                "web/canvas-source.js",
                "web/code-filter.js",
                "web/comparison-model.js",
                "web/comparison.js",
                "web/editor-canvas.css",
                "web/editor-canvas.js",
                "web/editor.css",
                "web/editor.js",
                "web/i18n.js",
                "web/english.js",
                "web/errors-en.js",
                "web/impact-model.js",
                "web/impact.css",
                "web/impact.js",
                "web/local-map.css",
                "web/local-map.js",
                "web/observations.css",
                "web/observations.js",
                "web/playback-model.js",
                "web/playback-view.js",
                "web/playback.css",
                "web/playback.js",
                "web/projection-shell.css",
                "web/projection-shell.js",
                "web/projections.css",
                "web/projections.js",
                "web/reconcile.css",
                "web/reconcile.js",
                "web/review.css",
                "web/review.js",
                "web/risk-model.js",
                "web/scenario-paths.js",
                "web/studio-catalog.css",
                "web/studio-map.css",
                "web/studio-route.css",
                "web/studio-route.js",
                "web/studio-shell.css",
                "web/summary.js",
                "web/test-catalog.css",
                "web/test-catalog.js",
                "web/test-levels.js",
                "web/trace.js",
                "web/views.js",
                "web/workspace.css",
                "web/workspace.js",
                *SAMPLE_LINKS["atlas"],
            ):
                target = Path(work) / path
                target.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(repo / path, target)
        destination = Path(work) / root if name == "atlas" else Path(work)
        shutil.copytree(
            source,
            destination,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", ".pytest_cache", "artifacts"),
        )
        if name == "atlas":
            # The demo grants code access only under tools/ and web/. Use the
            # installed dependency pins and setup script there without widening grants.
            runtime = Path(work) / "tools/runtime"
            runtime.mkdir()
            shutil.copyfile(repo / "requirements.txt", runtime / "requirements.txt")
            shutil.copyfile(repo / "setup-macos.sh", runtime / "setup-macos.sh")
            build = destination / "engineering/code.atlas"
            build.write_text(build.read_text(encoding="utf-8").replace(
                'file "requirements.txt"', 'file "tools/runtime/requirements.txt"'
            ).replace(
                'file "setup-macos.sh"', 'file "tools/runtime/setup-macos.sh"'
            ).replace(
                'source "setup-macos.sh"', 'source "tools/runtime/setup-macos.sh"'
            ), encoding="utf-8")
            release = [destination / "release" / f"{layer}.atlas" for layer in ("analysis", "code", "tests")]
            binding = destination / "audit-demo/binding.atlas"
            binding.write_text('atlas "1.0"\n', encoding="utf-8")
            for path in release:
                path.write_text('atlas "1.0"\n', encoding="utf-8")
            commit("Демо 1.0 · Сеансы, права, редактор и работа с ветками")
            git("tag", "demo-v1.0")
            git("branch", "atlas/demo/baseline")
            for path in release:
                shutil.copyfile(source / path.relative_to(destination), path)
            commit("Демо 2.0 · Отчёт CI для конкретной версии модели")
            git("tag", "demo-v2.0")
            if audit_demo:
                # The course snapshots are immutable. Keep reports off the ordinary main branch.
                binding.write_text('atlas "1.0"\n# Запись о коммите ещё не проверяется.\n', encoding="utf-8")
                commit("До изменения · Четыре проверки из пяти")
                git("tag", "demo-audit-before")
                reports.append(audit_report(git("rev-parse", "HEAD"), include_audit=False))
                shutil.copyfile(source / binding.relative_to(destination), binding)
                commit("После изменения · Проверка записи в журнале")
                git("tag", "demo-audit-after")
                reports.append(audit_report(git("rev-parse", "HEAD"), include_audit=True))
                git("-c", "user.name=Atlas", "-c", "user.email=atlas@localhost",
                    "commit", "--allow-empty", "-m", "Сам Atlas · Рабочая версия без учебного отчёта")
        else:
            commit("Исходная модель " + title)
        git("clone", "--quiet", "--bare", "--no-local", work, str(origin))
        # Never advance a sample whose main was changed outside the demo updater.
        git("--git-dir=" + str(origin.resolve()), "update-ref", "refs/atlas-demo/installed", "refs/heads/main")
    state.register(
        name,
        str(origin),
        root,
        "main",
        title,
        code,
        "tests" if name in SAMPLE_LINKS else "",
    )
    if name == "atlas":
        from .evidence import local_project, seed_inventory

        seed_inventory(state, name)
        if reports:
            project = local_project(state, name)
            for report in reports:
                project.execute("run", {"id": "CI"}, permissions("owner"), "main", {}, report)
    print(name, origin)


def main():
    os.umask(0o077)
    state = Store(home())
    with state.db() as db:
        if db.execute("SELECT id FROM projects LIMIT 1").fetchone():
            raise SystemExit("Используйте пустой каталог данных для демонстрационных проектов.")
    sample(state, "helpdesk", "Внутренняя поддержка")
    sample(state, "marketplace", "Маркетплейс")
    sample(state, "storefront", "Интернет-магазин")
    sample(state, "atlas", "Сам Atlas")


if __name__ == "__main__":
    main()
