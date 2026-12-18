"""Create isolated local Git repositories from the bundled examples."""

import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .admin import Store, home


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
        "tests/browser_architecture.py": "8c04a751fc9e3d28067c91ec8e4845683409c3e1",
        "tests/browser_audit.py": "a905fc8fa039b79c925749e4d02c45ac5d80e5e6",
        "tests/browser_canvas.py": "417782302b2abd0b393e51e9b47aa89a5bc8d257",
        "tests/browser_catalog.py": "e94dcc9b761e51995f388666f126eb17ae49bc80",
        "tests/browser_company.py": "91eb4bd10c77029a8acc2fef449c70e61f00badf",
        "tests/browser_explore.py": "56d6f076cad6cc2f0c9d463e7a44cfe01121c6ef",
        "tests/browser_features.py": "321a83e1edefad1e816dbfa99e75e0b8c4377982",
        "tests/browser_journeys.py": "9d5029831c1cb23e4ec67ee78beb6a5079efd509",
        "tests/browser_pipeline.py": "482dc829bc6ad9685cd3f14f031764ea45f6028e",
        "tests/browser_playback.py": "cb8602937f941b2239d3edefd93415ddc836db70",
        "tests/browser_review.py": "8e5a5a02f4b5ce3a59f74cad568d18fe8eda95ba",
        "tests/browser_settings.py": "b122a9caca03258d9bc0a9e0f6061cddcb40e120",
        "tests/browser_smoke.py": "e7c7143b07138869313268915fe854b63cdcb1c3",
        "tests/test_annotations.py": "0506e302783e9fc834f17cbd598b54214a772096",
        "tests/test_architecture.py": "ec01e2d429e213caaf18c316deb5b86446e70ec9",
        "tests/test_audit_api.py": "542e856f252583753bfc5a22aeae81af1263b7f7",
        "tests/test_company.py": "0aaf425ad3ceb59a87a4ceeca5c6562f648debed",
        "tests/test_comparison.py": "eae09e83e58218894cc141df238f30180ac30483",
        "tests/test_evidence.py": "e0e35f816e69e0d0bdd4de59e59cd2c0a58e6e37",
        "tests/test_example.py": "0b0ebf6555c2859f4588a2343e74621fa5ea59eb",
        "tests/test_impact.py": "c80283ab3cba8e84c1221feff5d4c56d1f4dde8d",
        "tests/test_internal_build.py": "96203ec16526e79ab87f8840c42bb84bdf34276d",
        "tests/test_inventory.py": "feb0b67f593330c51cdfb8fbbeb897067eeeb378",
        "tests/test_javascript_links.py": "9dbbc1bc2b2a3089ae4d0647ba379c12d07129d5",
        "tests/test_levels.py": "352985db31a760aeaa90277a05be2529f3f5ef23",
        "tests/test_local_demo.py": "2f684118cb6ffe8e76fad22947c29a7d349f00d2",
        "tests/test_manifest.py": "29601a75d6e1d35de9c5a2a27639aab8b843f989",
        "tests/test_markers.py": "63ab6299f6694769a09b8a16e25f3dac1aa9b6da",
        "tests/test_observations.py": "eed98bfe58e2594b2ab11c92e98f2bdde724bf2e",
        "tests/test_pipeline.py": "c4bbb8cfbd98e3213d4786845213225c18e076f3",
        "tests/test_placements.py": "65c68d4260aef1ca7cca8635dbda4647101b7265",
        "tests/test_playback.py": "6843cab8e08de051a5843756b2aabba664568ee7",
        "tests/test_reconcile.py": "f9ecc0ff5b30540e31510c68019f387e4ad1317b",
        "tests/test_repo.py": "3039f6e9b90aede4eec53530720a6af26bfa933e",
        "tests/test_requirements.py": "a2837cb79e993aa0bdf94c698a27ed5d2dae876c",
        "tests/test_results.py": "3ce3d47ec13d60404f08c6d2be9b3f8a98e00be0",
        "tests/test_risk_metrics.py": "e22621c7d60aaaffa014435288937e858ca00dfb",
        "tests/test_sample_links.py": "93973c18ba0886f630bf87989c2367e8b7571169",
        "tests/test_self_demo.py": "e374675e36f139ec29aba9d3c8acf15ff965937f",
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
        origin = "685b411a065960e3ec17bc4253adfe9141fa0ec1"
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


def sample(state, name, title):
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
                "tools/admin.py",
                "tools/atlas.py",
                "tools/catalog.py",
                "tools/check_self.py",
                "tools/company.py",
                "tools/comparison.py",
                "tools/evidence.py",
                "tools/layers.py",
                "tools/links.py",
                "tools/local_demo.py",
                "tools/map.py",
                "tools/observations.py",
                "tools/pipeline.py",
                "tools/publish.py",
                "tools/pytest_atlas.py",
                "tools/reconcile.py",
                "tools/repo.py",
                "tools/scan.py",
                "tools/seed.py",
                "tools/service.py",
                "tools/web.py",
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
            release = list(destination.glob("release-*.atlas"))
            for path in release:
                path.write_text('atlas "0.1"\n', encoding="utf-8")
            commit("Демо 1.0 · Сеансы, права, редактор и работа с ветками")
            git("tag", "demo-v1.0")
            git("branch", "atlas/demo/baseline")
            for path in release:
                shutil.copyfile(source / path.name, path)
            commit("Демо 2.0 · Отчёт CI для конкретной версии модели")
            git("tag", "demo-v2.0")
        else:
            commit("Исходная модель " + title)
        git("clone", "--quiet", "--bare", "--no-local", work, str(origin))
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
        from .evidence import seed_inventory

        seed_inventory(state, name)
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
